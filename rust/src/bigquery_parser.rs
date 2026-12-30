// Copyright (C) 2018-present Jesus Lara
//
// bigquery_parser.rs — BigQuery-specific filter_conditions with rayon parallelism.
// Extends the base filter logic with BigQuery JSON support:
// JSON_VALUE(), dot-notation field access, standard SQL WHERE operators.
// Does NOT include PG-specific features (ILIKE, array types, range types, JSONB).

use pyo3::prelude::*;
use pyo3::types::PyDict;
use rayon::prelude::*;
use regex::Regex;
use std::collections::HashMap;
use std::sync::LazyLock;

use crate::filter_common::{apply_where_clause, base_key};
use crate::filter_common::{has_between_prefix, is_canonical_between};
use crate::partial_match::{
    bq_like_literal, build_like_pattern, check_entries, like_escape, lookup, resolve_key_suffix, MatchKind,
    PartialMatchOp,
};
use crate::safe_dict::safe_format_map_rust;
use crate::validators::{bq_quote_string, field_components, is_integer};

/// BigQuery comparison tokens.
const COMPARISON_TOKENS: &[&str] = &[">=", "<=", "<>", "!=", "<", ">"];

/// Valid SQL operators for list-based conditions.
const VALID_OPERATORS: &[&str] = &["<", ">", ">=", "<=", "<>", "!=", "IS NOT", "IS"];

/// Regex for detecting JSON dot-notation fields (e.g., `metadata.region`).
static JSON_DOT_PATTERN: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^([a-zA-Z0-9_]+)\.([a-zA-Z0-9_.]+)$").unwrap());

/// Dotted JSON member path allowed inside `JSON_VALUE(f, '$.<member>')` (FEAT-162):
/// `region`, `address.city`. Rejects anything that could close the string literal.
static JSON_MEMBER_PATTERN: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$").unwrap());

// ---------------------------------------------------------------------------
// Rust-native types for parallel processing (Send + Sync)
// ---------------------------------------------------------------------------

/// Represents a filter value extracted from Python into Rust-native types.
#[derive(Debug, Clone)]
enum FilterValue {
    Str(String),
    Int(i64),
    Float(f64),
    Bool(bool),
    List(Vec<FilterValue>),
    Dict(Vec<(String, FilterValue)>),
    Null,
}

impl FilterValue {
    /// Extract to a display string.
    fn as_str(&self) -> String {
        match self {
            FilterValue::Str(s) => s.clone(),
            FilterValue::Int(i) => i.to_string(),
            FilterValue::Float(f) => f.to_string(),
            FilterValue::Bool(b) => b.to_string(),
            FilterValue::Null => "NULL".to_string(),
            FilterValue::List(_) => String::new(),
            FilterValue::Dict(_) => String::new(),
        }
    }
}

/// A single filter entry ready for parallel processing.
#[derive(Debug, Clone)]
struct FilterEntry {
    key: String,
    value: FilterValue,
    format_hint: Option<String>,
}

// ---------------------------------------------------------------------------
// JSON field detection
// ---------------------------------------------------------------------------

/// Parse a field key for JSON dot-notation.
/// Returns (field_expression, is_json) where field_expression is either
/// `JSON_VALUE(col, '$.path')` or the raw key.
fn resolve_json_field(key: &str, format_hint: Option<&str>) -> (String, bool) {
    // Check dot-notation first: metadata.region -> JSON_VALUE(metadata, '$.region')
    if let Some(caps) = JSON_DOT_PATTERN.captures(key) {
        let column = &caps[1];
        let path = &caps[2];
        return (
            format!("JSON_VALUE({}, '$.{}')", column, path),
            true,
        );
    }
    // Check format_hint for "json" type
    if format_hint == Some("json") {
        return (format!("JSON_VALUE({}, '$')", key), true);
    }
    (key.to_string(), false)
}

// ---------------------------------------------------------------------------
// Extraction from Python types (runs on GIL thread)
// ---------------------------------------------------------------------------

/// Recursively extract a Python object into a FilterValue.
fn extract_filter_value(obj: &Bound<'_, pyo3::types::PyAny>) -> FilterValue {
    // Order matters: check bool before int (Python bool is a subclass of int)
    if let Ok(b) = obj.extract::<bool>() {
        return FilterValue::Bool(b);
    }
    if let Ok(i) = obj.extract::<i64>() {
        return FilterValue::Int(i);
    }
    if let Ok(f) = obj.extract::<f64>() {
        if f.fract() != 0.0 {
            return FilterValue::Float(f);
        }
        return FilterValue::Int(f as i64);
    }
    if let Ok(s) = obj.extract::<String>() {
        return FilterValue::Str(s);
    }
    if let Ok(dict) = obj.cast::<PyDict>() {
        let entries: Vec<(String, FilterValue)> = dict
            .iter()
            .filter_map(|(k, v)| {
                k.extract::<String>()
                    .ok()
                    .map(|key| (key, extract_filter_value(&v)))
            })
            .collect();
        return FilterValue::Dict(entries);
    }
    if let Ok(list) = obj.extract::<Vec<Bound<'_, pyo3::types::PyAny>>>() {
        let items: Vec<FilterValue> = list.iter().map(|item| extract_filter_value(item)).collect();
        return FilterValue::List(items);
    }
    // Final fallback: try str()
    if let Ok(s) = obj.str() {
        return FilterValue::Str(s.to_string());
    }
    FilterValue::Null
}

// ---------------------------------------------------------------------------
// Per-entry condition builder (runs in parallel via rayon)
// ---------------------------------------------------------------------------

/// Validate and produce a safe column key (FEAT-162; the FEAT-103 rule of
/// `bigquery.pyx` and `pg_safe_identifier_key` in `pgsql_parser.rs`).
///
/// Suffix markers (`|!~#@:`) are ignored for the check. Numeric keys are
/// double-quoted, alphanumeric/underscore/dot keys pass through unchanged, and
/// anything else — including a key that is empty once stripped — is rejected.
fn bq_safe_identifier_key(key: &str) -> Option<String> {
    let stripped = key.trim_end_matches(|c: char| matches!(c, '|' | '!' | '~' | '#' | '@' | ':'));
    if stripped.is_empty() {
        return None;
    }
    if stripped.parse::<i64>().is_ok() || is_integer(stripped) {
        return Some(format!("\"{}\"", key));
    }
    if stripped.chars().all(|c| c.is_alphanumeric() || c == '_' || c == '.') {
        Some(key.to_string())
    } else {
        None
    }
}

/// True when `member` may be interpolated into `JSON_VALUE(f, '$.<member>')`.
fn bq_safe_json_member(member: &str) -> bool {
    JSON_MEMBER_PATTERN.is_match(member)
}

/// Process a single filter entry into a WHERE condition string.
fn process_entry(entry: &FilterEntry) -> Option<String> {
    let key = &entry.key;
    let value = &entry.value;
    let format_hint = entry.format_hint.as_deref();

    // SECURITY (FEAT-162): the key must be a safe identifier; an unsafe key drops the condition.
    let quoted_key = bq_safe_identifier_key(key)?;

    // Get field components for suffix detection
    let components = field_components(key);
    let (raw_name, raw_end) = if !components.is_empty() {
        (components[0].1.clone(), components[0].2.clone())
    } else {
        (key.clone(), String::new())
    };

    // `field_components` does not parse dotted JSON names, so resolve the base
    // expression explicitly when a dotted key carries the negation suffix.
    let is_negated = raw_end == "!" || key.ends_with('!');
    let (name, end) = if is_negated {
        let base_quoted = bq_safe_identifier_key(base_key(key))?;
        let (base_expr, _) = resolve_json_field(&base_quoted, format_hint);
        (base_expr, "!".to_string())
    } else {
        (raw_name, raw_end)
    };

    // Resolve JSON field expression. It keeps the `!`, so a branch that cannot
    // negate renders invalid SQL instead of the opposite condition.
    let (field_expr, _is_json) = resolve_json_field(&quoted_key, format_hint);

    match value {
        FilterValue::Dict(entries) => {
            // FEAT-173: a single partial-matching operator renders the base column with the
            // key suffix applied (validated up front by check_entries in bq_filter_conditions).
            if let [(op, FilterValue::Str(s))] = entries.as_slice() {
                if let Some(pm) = lookup(op) {
                    let resolved = resolve_key_suffix(key, pm).ok()?;
                    let base_quoted = bq_safe_identifier_key(base_key(key))?;
                    let (base_expr, _) = resolve_json_field(&base_quoted, format_hint);
                    return Some(bq_partial_match_condition(&base_expr, resolved, s));
                }
            }
            process_dict_value(&field_expr, entries)
        }
        FilterValue::List(items) => {
            process_list_value(&field_expr, items, &name, &end, format_hint)
        }
        FilterValue::Str(s) => {
            process_str_value(&field_expr, s, &name, &end)
        }
        FilterValue::Int(_) | FilterValue::Bool(_) | FilterValue::Float(_) if end == "!" => {
            // SECURITY (FEAT-191): typed negated values use the base expression.
            Some(format!("{} != {}", name, value.as_str()))
        }
        FilterValue::Int(i) => Some(format!("{} = {}", field_expr, i)),
        FilterValue::Bool(b) => Some(format!("{} = {}", field_expr, b)),
        FilterValue::Float(f) => Some(format!("{} = {}", field_expr, f)),
        FilterValue::Null => None,
    }
}

/// Render one partial-matching operator for BigQuery (FEAT-180, spec section 2). Regex never reaches
/// here (rejected in Phase 1 with supports_regex = false).
fn bq_partial_match_condition(field_expr: &str, op: &PartialMatchOp, operand: &str) -> String {
    let like = if op.negated { "NOT LIKE" } else { "LIKE" };
    let lit = bq_like_literal(&build_like_pattern(op, operand, like_escape));
    if op.insensitive {
        format!("LOWER({}) {} LOWER({})", field_expr, like, lit)
    } else {
        format!("{} {} {}", field_expr, like, lit)
    }
}

/// Comparison-dict operand: numbers bare, everything else a BigQuery string
/// literal. BigQuery is strictly typed — `INT64 > STRING` is an error (FEAT-168).
fn dict_operand(v: &FilterValue) -> String {
    match v {
        FilterValue::Int(i) => i.to_string(),
        FilterValue::Float(f) if f.is_finite() => f.to_string(),
        other => bq_quote_string(&other.as_str()),
    }
}

/// Handle dict-typed filter values: comparison tokens and JSON extraction.
fn process_dict_value(
    field_expr: &str,
    entries: &[(String, FilterValue)],
) -> Option<String> {
    if entries.is_empty() {
        return None;
    }

    let all_comparisons = entries
        .iter()
        .all(|(op, _)| COMPARISON_TOKENS.contains(&op.as_str()));
    if all_comparisons {
        let rendered: Vec<String> = entries
            .iter()
            .map(|(op, v)| format!("{} {} {}", field_expr, op, dict_operand(v)))
            .collect();
        return Some(if rendered.len() == 1 {
            rendered[0].clone()
        } else {
            format!("({})", rendered.join(" AND "))
        });
    }

    let (op, v) = &entries[0];

    if entries.len() == 1 {
        if let (Some(pm), FilterValue::Str(s)) = (lookup(op), v) {
            debug_assert!(pm.kind == MatchKind::Like);
            return Some(bq_partial_match_condition(field_expr, pm, s));
        }
    }

    // Standard comparison tokens
    if COMPARISON_TOKENS.contains(&op.as_str()) {
        return Some(format!("{} {} {}", field_expr, op, dict_operand(v)));
    }

    // For BigQuery, dict values with non-comparison keys are JSON extraction
    // JSON_VALUE(field, '$.key') = value
    if entries.len() == 1 {
        let val_str = v.as_str();
        // SECURITY (FEAT-162): `op` lands inside a string literal — only an identifier path may be rendered.
        if !bq_safe_json_member(op) {
            return None;
        }
        let json_expr = format!("JSON_VALUE({}, '$.{}')", field_expr, op);
        return Some(format!("{} = {}", json_expr, bq_quote_string(&val_str)));
    }

    None
}

/// Handle list-typed filter values: operators, BETWEEN, IN, NOT IN.
fn process_list_value(
    field_expr: &str,
    items: &[FilterValue],
    name: &str,
    end: &str,
    format_hint: Option<&str>,
) -> Option<String> {
    if items.is_empty() {
        return None;
    }

    let first_str = items[0].as_str();

    // Check if first item is a valid operator
    if VALID_OPERATORS.contains(&first_str.as_str()) && items.len() > 1 {
        // SECURITY (FEAT-191): the operand is data; IS / IS NOT accept only these keywords.
        if first_str.starts_with("IS") {
            let word = items[1].as_str().to_uppercase();
            if !matches!(word.as_str(), "NULL" | "TRUE" | "FALSE") {
                return None;
            }
            return Some(format!("{} {} {}", field_expr, first_str, word));
        }
        return Some(format!(
            "{} {} {}",
            field_expr,
            first_str,
            dict_operand(&items[1])
        ));
    }

    // date/datetime BETWEEN
    if format_hint == Some("date") || format_hint == Some("datetime") {
        if items.len() >= 2 {
            let v0 = items[0].as_str();
            let v1 = items[1].as_str();
            if end == "!" {
                return Some(format!(
                    "{} NOT BETWEEN {} AND {}",
                    name,
                    bq_quote_string(&v0),
                    bq_quote_string(&v1)
                ));
            } else {
                return Some(format!(
                    "{} BETWEEN {} AND {}",
                    name,
                    bq_quote_string(&v0),
                    bq_quote_string(&v1)
                ));
            }
        }
    }

    // Build IN clause from list values
    let val_str: String = items
        .iter()
        .map(|v| bq_quote_string(&v.as_str()))
        .collect::<Vec<_>>()
        .join(",");

    if end == "!" {
        Some(format!("{} NOT IN ({})", name, val_str))
    } else if val_str.is_empty() {
        Some(format!("{} IN (NULL)", field_expr))
    } else {
        Some(format!("{} IN ({})", field_expr, val_str))
    }
}

/// Handle string-typed filter values with BigQuery SQL syntax.
fn process_str_value(
    field_expr: &str,
    value: &str,
    name: &str,
    end: &str,
) -> Option<String> {
    // BETWEEN in value string — SECURITY (FEAT-168): only the canonical form is spliced
    if has_between_prefix(value) {
        if !is_canonical_between(value) {
            return None;
        }
        return Some(format!("({} {})", field_expr, value));
    }
    // NULL checks
    // SECURITY (FEAT-191): a negated key inverts the null check.
    let negated = end == "!";
    if value == "null" || value == "NULL" {
        return Some(if negated {
            format!("{} IS NOT NULL", name)
        } else {
            format!("{} IS NULL", field_expr)
        });
    }
    if value == "!null" || value == "!NULL" {
        return Some(if negated {
            format!("{} IS NULL", name)
        } else {
            format!("{} IS NOT NULL", field_expr)
        });
    }
    // Negation with end marker
    if end == "!" {
        // SECURITY (FEAT-191): a negated value is data, never raw SQL.
        return Some(format!("{} != {}", name, bq_quote_string(value)));
    }
    // Negation with ! prefix
    if value.starts_with('!') {
        return Some(format!(
            "{} != {}",
            field_expr,
            bq_quote_string(&value[1..])
        ));
    }
    // Default: quoted equality
    Some(format!("{}={}", field_expr, bq_quote_string(value)))
}

// ---------------------------------------------------------------------------
// Public PyO3 function
// ---------------------------------------------------------------------------

/// BigQuery-specific filter_conditions with parallel processing.
///
/// 1. Extracts filter entries from Python dict into Rust-native structs (GIL)
/// 2. Processes each entry in parallel via rayon (no GIL required)
/// 3. Joins results and applies WHERE clause to SQL template
#[pyfunction]
#[pyo3(signature = (sql, filter_dict, cond_definition))]
pub fn bq_filter_conditions(
    sql: &str,
    filter_dict: &Bound<'_, PyDict>,
    cond_definition: &Bound<'_, PyDict>,
) -> PyResult<String> {
    // Phase 1: Extract from Python (serial, holds GIL)
    let entries: Vec<FilterEntry> = filter_dict
        .iter()
        .map(|(key_obj, value_obj)| {
            let key: String = key_obj.extract().unwrap_or_default();
            let format_hint: Option<String> = cond_definition
                .get_item(base_key(&key))
                .ok()
                .flatten()
                .and_then(|v| v.extract().ok());
            let value = extract_filter_value(&value_obj);
            // Validate against the raw Python operands: `extract_filter_value` renders `None` as the
            // string "None", which would pass for a valid string operand.
            if let Ok(raw) = value_obj.cast::<PyDict>() {
                let pairs: Vec<(String, Option<String>)> = raw
                    .iter()
                    .map(|(k, v)| {
                        (
                            k.extract::<String>().unwrap_or_default(),
                            v.extract::<String>().ok(),
                        )
                    })
                    .collect();
                let partial_entries: Vec<(&str, Option<&str>)> =
                    pairs.iter().map(|(k, v)| (k.as_str(), v.as_deref())).collect();
                check_entries(&key, &partial_entries, false)?;
            }
            Ok(FilterEntry {
                key,
                value,
                format_hint,
            })
        })
        .collect::<PyResult<Vec<FilterEntry>>>()?;

    // Phase 2: Process in parallel (no GIL, pure Rust)
    let where_cond: Vec<String> = entries
        .par_iter()
        .filter_map(|entry| process_entry(entry))
        .collect();

    // Phase 3: Apply WHERE clause to SQL
    apply_where_clause(sql, &where_cond)
}

/// BigQuery JSON field processing for SELECT clause.
///
/// Transforms fields with dot-notation into JSON_VALUE() expressions.
/// e.g., "metadata.region" -> "JSON_VALUE(metadata, '$.region') AS region"
#[pyfunction]
#[pyo3(signature = (sql, fields, add_fields, query_raw, cond_definition))]
pub fn bq_process_fields(
    sql: &str,
    fields: Vec<String>,
    add_fields: bool,
    query_raw: &str,
    cond_definition: &Bound<'_, PyDict>,
) -> PyResult<String> {
    if fields.is_empty() {
        // No fields to process, check for {fields} placeholder
        if query_raw.contains("{fields}") {
            // Return sql with * substituted
            let mut m = HashMap::new();
            m.insert("fields".to_string(), "*".to_string());
            return Ok(safe_format_map_rust(sql, &m));
        }
        return Ok(sql.to_string());
    }

    // Process each field for JSON dot-notation
    let processed: Vec<String> = fields
        .iter()
        .map(|field| {
            let format_hint: Option<String> = cond_definition
                .get_item(field)
                .ok()
                .flatten()
                .and_then(|v| v.extract().ok());

            let (expr, is_json) = resolve_json_field(field, format_hint.as_deref());

            if is_json && !field.contains(" AS ") && !field.contains(" as ") {
                // Add alias from the last part of the dot-notation
                let alias = field.rsplit('.').next().unwrap_or(field);
                format!("{} AS {}", expr, alias)
            } else {
                expr
            }
        })
        .collect();

    let fields_str = processed.join(", ");

    let mut result = sql.to_string();

    if add_fields {
        // Add fields after existing SELECT fields
        // Find SELECT ... FROM pattern and append
        if let Some(from_idx) = result.to_uppercase().find("FROM") {
            // Find the SELECT fields portion
            let prefix = &result[..from_idx];
            let suffix = &result[from_idx..];
            // Append new fields before FROM
            result = format!("{}, {} {}", prefix.trim_end(), fields_str, suffix);
        }
    } else {
        // Replace * with fields or substitute {fields}
        result = result.replace(" * FROM", &format!(" {{fields}} FROM"));
        let mut m = HashMap::new();
        m.insert("fields".to_string(), fields_str);
        result = safe_format_map_rust(&result, &m);
    }

    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    // -- JSON field detection tests --

    #[test]
    fn test_resolve_json_dot_notation() {
        let (expr, is_json) = resolve_json_field("metadata.region", None);
        assert!(is_json);
        assert_eq!(expr, "JSON_VALUE(metadata, '$.region')");
    }

    #[test]
    fn test_resolve_json_nested_dot() {
        let (expr, is_json) = resolve_json_field("data.address.city", None);
        assert!(is_json);
        assert_eq!(expr, "JSON_VALUE(data, '$.address.city')");
    }

    #[test]
    fn test_resolve_json_format_hint() {
        let (expr, is_json) = resolve_json_field("metadata", Some("json"));
        assert!(is_json);
        assert_eq!(expr, "JSON_VALUE(metadata, '$')");
    }

    #[test]
    fn test_resolve_non_json_field() {
        let (expr, is_json) = resolve_json_field("territory_id", None);
        assert!(!is_json);
        assert_eq!(expr, "territory_id");
    }

    #[test]
    fn test_pm_bq_like_family() {
        let cases = [
            ("like", "a_%", "n LIKE \"a_%\""),
            ("not_like", "a_%", "n NOT LIKE \"a_%\""),
            ("ilike", "a_%", "LOWER(n) LIKE LOWER(\"a_%\")"),
            ("not_ilike", "a_%", "LOWER(n) NOT LIKE LOWER(\"a_%\")"),
            ("startswith", "abc", "n LIKE \"abc%\""),
            ("not_startswith", "abc", "n NOT LIKE \"abc%\""),
            ("istartswith", "abc", "LOWER(n) LIKE LOWER(\"abc%\")"),
            ("not_istartswith", "abc", "LOWER(n) NOT LIKE LOWER(\"abc%\")"),
            ("endswith", "abc", "n LIKE \"%abc\""),
            ("not_endswith", "abc", "n NOT LIKE \"%abc\""),
            ("iendswith", "abc", "LOWER(n) LIKE LOWER(\"%abc\")"),
            ("not_iendswith", "abc", "LOWER(n) NOT LIKE LOWER(\"%abc\")"),
            ("contains", "abc", "n LIKE \"%abc%\""),
            ("not_contains", "abc", "n NOT LIKE \"%abc%\""),
            ("icontains", "abc", "LOWER(n) LIKE LOWER(\"%abc%\")"),
            ("not_icontains", "abc", "LOWER(n) NOT LIKE LOWER(\"%abc%\")"),
        ];

        for (name, operand, expected) in cases {
            let op = lookup(name).unwrap();
            assert_eq!(bq_partial_match_condition("n", op, operand), expected);
        }
    }

    #[test]
    fn test_pm_bq_contains_percent() {
        let op = lookup("contains").unwrap();
        assert_eq!(bq_partial_match_condition("n", op, "50%"), r#"n LIKE "%50\\%%""#);
    }

    #[test]
    fn test_pm_bq_dict_precedence() {
        let partial = vec![("contains".to_string(), FilterValue::Str("abc".to_string()))];
        assert_eq!(process_dict_value("f", &partial), Some("f LIKE \"%abc%\"".to_string()));

        let json = vec![("other".to_string(), FilterValue::Str("x".to_string()))];
        assert_eq!(
            process_dict_value("f", &json),
            Some("JSON_VALUE(f, '$.other') = \"x\"".to_string())
        );
    }

    #[test]
    fn test_pm_bq_invalid_operands_are_rejected_in_phase_one() {
        Python::initialize();
        Python::attach(|py| {
            let filters = PyDict::new(py);
            let contains = PyDict::new(py);
            contains.set_item("contains", "ab").unwrap();
            filters.set_item("n", contains).unwrap();
            let definitions = PyDict::new(py);
            let error = bq_filter_conditions("SELECT * FROM t", &filters, &definitions).unwrap_err();
            assert_eq!(
                error.to_string(),
                "ValueError: contains on 'n' requires at least 3 characters (got 2)"
            );

            let regex = PyDict::new(py);
            regex.set_item("regex", "a.*").unwrap();
            filters.set_item("n", regex).unwrap();
            let error = bq_filter_conditions("SELECT * FROM t", &filters, &definitions).unwrap_err();
            assert_eq!(
                error.to_string(),
                "ValueError: regex on 'n': regex operators are not supported by this query parser"
            );
        });
    }

    // -- process_entry tests --

    #[test]
    fn test_process_str_null() {
        let entry = FilterEntry {
            key: "status".to_string(),
            value: FilterValue::Str("null".to_string()),
            format_hint: None,
        };
        assert_eq!(process_entry(&entry), Some("status IS NULL".to_string()));
    }

    #[test]
    fn test_process_str_not_null() {
        let entry = FilterEntry {
            key: "status".to_string(),
            value: FilterValue::Str("!null".to_string()),
            format_hint: None,
        };
        assert_eq!(
            process_entry(&entry),
            Some("status IS NOT NULL".to_string())
        );
    }

    #[test]
    fn test_process_str_negation() {
        let entry = FilterEntry {
            key: "status".to_string(),
            value: FilterValue::Str("!active".to_string()),
            format_hint: None,
        };
        assert_eq!(
            process_entry(&entry),
            Some("status != \"active\"".to_string())
        );
    }

    #[test]
    fn test_process_bool() {
        let entry = FilterEntry {
            key: "active".to_string(),
            value: FilterValue::Bool(true),
            format_hint: None,
        };
        assert_eq!(
            process_entry(&entry),
            Some("active = true".to_string())
        );
    }

    #[test]
    fn test_process_int() {
        let entry = FilterEntry {
            key: "age".to_string(),
            value: FilterValue::Int(25),
            format_hint: None,
        };
        assert_eq!(
            process_entry(&entry),
            Some("age = 25".to_string())
        );
    }

    #[test]
    fn test_process_str_equality() {
        let entry = FilterEntry {
            key: "name".to_string(),
            value: FilterValue::Str("John".to_string()),
            format_hint: None,
        };
        assert_eq!(
            process_entry(&entry),
            Some("name=\"John\"".to_string())
        );
    }

    #[test]
    fn test_process_str_with_single_quote() {
        // NAV-8095: apostrophe in value must produce double-quoted BigQuery string.
        let entry = FilterEntry {
            key: "retailer".to_string(),
            value: FilterValue::Str("Sam's Club".to_string()),
            format_hint: None,
        };
        let result = process_entry(&entry).unwrap();
        assert_eq!(result, "retailer=\"Sam's Club\"");
        assert!(!result.contains("Sams Club"), "apostrophe must not be stripped");
        assert!(!result.contains("Sam''s Club"), "PostgreSQL-style escaping must not appear");
    }

    // -- JSON field filter tests --

    #[test]
    fn test_process_json_dot_notation_equality() {
        let entry = FilterEntry {
            key: "metadata.region".to_string(),
            value: FilterValue::Str("us-east-1".to_string()),
            format_hint: None,
        };
        assert_eq!(
            process_entry(&entry),
            Some("JSON_VALUE(metadata, '$.region')=\"us-east-1\"".to_string())
        );
    }

    #[test]
    fn test_process_json_dot_notation_null() {
        let entry = FilterEntry {
            key: "data.status".to_string(),
            value: FilterValue::Str("null".to_string()),
            format_hint: None,
        };
        assert_eq!(
            process_entry(&entry),
            Some("JSON_VALUE(data, '$.status') IS NULL".to_string())
        );
    }

    #[test]
    fn test_process_json_format_hint() {
        let entry = FilterEntry {
            key: "config".to_string(),
            value: FilterValue::Str("active".to_string()),
            format_hint: Some("json".to_string()),
        };
        assert_eq!(
            process_entry(&entry),
            Some("JSON_VALUE(config, '$')=\"active\"".to_string())
        );
    }

    // -- FEAT-162 key hardening (all named test_bqkey_* for the cargo filter) --

    #[test]
    fn test_bqkey_identifier_plain() {
        assert_eq!(bq_safe_identifier_key("name").as_deref(), Some("name"));
        assert_eq!(bq_safe_identifier_key("meta.region").as_deref(), Some("meta.region"));
        assert_eq!(bq_safe_identifier_key("col!").as_deref(), Some("col!"));
        assert_eq!(bq_safe_identifier_key("col|").as_deref(), Some("col|"));
        assert_eq!(bq_safe_identifier_key("123").as_deref(), Some("\"123\""));
    }

    #[test]
    fn test_bqkey_identifier_rejects() {
        for key in ["a b", "a;drop", "x') OR 1=1 --", "", "!", "||", "n) = 1 OR 1=1 --", "a\"b"] {
            assert!(bq_safe_identifier_key(key).is_none(), "accepted {key:?}");
        }
    }

    #[test]
    fn test_bqkey_json_member() {
        for member in ["region", "a.b.c", "_x1", "A9"] {
            assert!(bq_safe_json_member(member), "rejected {member:?}");
        }
        for member in ["x') = \"\" OR TRUE OR ('", "a-b", ".a", "a.", "", "a b", "9a", "a..b", "a'b"] {
            assert!(!bq_safe_json_member(member), "accepted {member:?}");
        }
    }

    #[test]
    fn test_bqkey_entry_unsafe_key_dropped() {
        let hostile = "n) = 1 OR 1=1 --";
        let values = vec![
            FilterValue::Str("v".to_string()),
            FilterValue::Dict(vec![("contains".to_string(), FilterValue::Str("abc".to_string()))]),
            FilterValue::Dict(vec![(">".to_string(), FilterValue::Int(1))]),
            FilterValue::List(vec![FilterValue::Str("a".to_string())]),
            FilterValue::Int(1),
        ];
        for value in values {
            let entry = FilterEntry { key: hostile.to_string(), value, format_hint: None };
            assert!(process_entry(&entry).is_none());
        }
    }

    #[test]
    fn test_bqkey_dict_unsafe_member_dropped() {
        let entry = FilterEntry {
            key: "meta".to_string(),
            value: FilterValue::Dict(vec![(
                "x') = \"\" OR TRUE OR ('".to_string(),
                FilterValue::Str("v".to_string()),
            )]),
            format_hint: None,
        };
        assert!(process_entry(&entry).is_none());
        let safe = FilterEntry {
            key: "meta".to_string(),
            value: FilterValue::Dict(vec![("region".to_string(), FilterValue::Str("us".to_string()))]),
            format_hint: None,
        };
        assert_eq!(
            process_entry(&safe).as_deref(),
            Some("JSON_VALUE(meta, '$.region') = \"us\"")
        );
    }

    #[test]
    fn test_bqkey_partial_match_safe_key_renders() {
        let entry = FilterEntry {
            key: "n".to_string(),
            value: FilterValue::Dict(vec![("contains".to_string(), FilterValue::Str("abc".to_string()))]),
            format_hint: None,
        };
        assert_eq!(process_entry(&entry).as_deref(), Some("n LIKE \"%abc%\""));
    }

    #[test]
    fn test_process_json_dict_extraction() {
        let entry = FilterEntry {
            key: "metadata".to_string(),
            value: FilterValue::Dict(vec![
                ("region".to_string(), FilterValue::Str("us-east-1".to_string())),
            ]),
            format_hint: None,
        };
        let result = process_entry(&entry).unwrap();
        assert!(result.contains("JSON_VALUE"));
        assert!(result.contains("region"));
        assert!(result.contains("us-east-1"));
    }

    // -- List filter tests --

    #[test]
    fn test_process_list_in_clause() {
        let entry = FilterEntry {
            key: "status".to_string(),
            value: FilterValue::List(vec![
                FilterValue::Str("active".to_string()),
                FilterValue::Str("pending".to_string()),
            ]),
            format_hint: None,
        };
        assert_eq!(
            process_entry(&entry),
            Some("status IN (\"active\",\"pending\")".to_string())
        );
    }

    #[test]
    fn test_process_date_between() {
        let entry = FilterEntry {
            key: "created_at".to_string(),
            value: FilterValue::List(vec![
                FilterValue::Str("2024-01-01".to_string()),
                FilterValue::Str("2024-12-31".to_string()),
            ]),
            format_hint: Some("date".to_string()),
        };
        assert_eq!(
            process_entry(&entry),
            Some("created_at BETWEEN \"2024-01-01\" AND \"2024-12-31\"".to_string())
        );
    }

    // -- Comparison token tests --

    #[test]
    fn test_process_comparison_token() {
        let entry = FilterEntry {
            key: "age".to_string(),
            value: FilterValue::Dict(vec![
                (">=".to_string(), FilterValue::Str("18".to_string())),
            ]),
            format_hint: None,
        };
        assert_eq!(
            process_entry(&entry),
            Some("age >= \"18\"".to_string())
        );
    }

    #[test]
    fn test_process_comparison_tokens_are_anded() {
        let entry = FilterEntry {
            key: "age".to_string(),
            value: FilterValue::Dict(vec![
                (">".to_string(), FilterValue::Str("18".to_string())),
                ("<".to_string(), FilterValue::Str("65".to_string())),
            ]),
            format_hint: None,
        };
        assert_eq!(
            process_entry(&entry),
            Some("(age > \"18\" AND age < \"65\")".to_string())
        );
    }

    #[test]
    fn test_process_between_in_string() {
        let entry = FilterEntry {
            key: "date".to_string(),
            value: FilterValue::Str("BETWEEN '2024-01-01' AND '2024-12-31'".to_string()),
            format_hint: None,
        };
        assert_eq!(
            process_entry(&entry),
            Some("(date BETWEEN '2024-01-01' AND '2024-12-31')".to_string())
        );
    }

    #[test]
    fn feat168_numeric_comparison_operands_are_bare() {
        let entry = FilterEntry {
            key: "x".to_string(),
            value: FilterValue::Dict(vec![
                (">".to_string(), FilterValue::Int(1)),
                ("<".to_string(), FilterValue::Float(9.5)),
            ]),
            format_hint: None,
        };
        assert_eq!(process_entry(&entry), Some("(x > 1 AND x < 9.5)".to_string()));
    }

    #[test]
    fn feat168_string_comparison_operand_stays_quoted() {
        let entry = FilterEntry {
            key: "x".to_string(),
            value: FilterValue::Dict(vec![(">".to_string(), FilterValue::Str("b".to_string()))]),
            format_hint: None,
        };
        assert_eq!(process_entry(&entry), Some("x > \"b\"".to_string()));
    }

    #[test]
    fn feat168_non_finite_float_operand_is_quoted() {
        assert_eq!(dict_operand(&FilterValue::Float(f64::NAN)), "\"NaN\"");
    }

    #[test]
    fn feat168_mixed_dict_comparison_operand_is_never_raw() {
        let entries = vec![
            (">".to_string(), FilterValue::Str("1 OR 1=1".to_string())),
            ("name".to_string(), FilterValue::Str("a".to_string())),
        ];
        assert_eq!(
            process_dict_value("x", &entries),
            Some("x > \"1 OR 1=1\"".to_string())
        );
    }

    #[test]
    fn feat168_non_canonical_between_is_dropped() {
        for value in ["BETWEEN 1 AND 2 OR 1=1", "BETWEEN 1 AND 2;", "BETWEEN x AND y"] {
            assert_eq!(process_str_value("amount", value, "amount", ""), None, "{value}");
        }
        assert_eq!(
            process_str_value("amount", "BETWEEN 100 AND 500", "amount", ""),
            Some("(amount BETWEEN 100 AND 500)".to_string())
        );
    }

    // -- WHERE clause tests --

    #[test]
    fn test_apply_where_clause_filter() {
        let result = apply_where_clause(
            "SELECT * FROM t {filter}",
            &["a=1".to_string()],
        )
        .unwrap();
        assert_eq!(result, "SELECT * FROM t  WHERE a=1");
    }

    #[test]
    fn test_apply_where_clause_existing_where() {
        let result = apply_where_clause(
            "SELECT * FROM t WHERE x=0",
            &["a=1".to_string()],
        )
        .unwrap();
        assert_eq!(result, "SELECT * FROM t WHERE x=0 AND a=1");
    }

    #[test]
    fn test_apply_where_clause_empty() {
        let result = apply_where_clause(
            "SELECT * FROM t {filter}",
            &[],
        )
        .unwrap();
        assert_eq!(result, "SELECT * FROM t ");
    }
}
