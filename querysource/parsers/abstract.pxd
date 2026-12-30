# cython: language_level=3, embedsignature=True
# Copyright (C) 2018-present Jesus Lara
#
# file: abstract.pxd
from libc.stdint cimport int32_t
from ..models import QueryObject


cdef class AbstractParser:
    cdef str _name_
    cdef public object logger
    cdef public str query_raw
    cdef public object definition
    cdef public object conditions
    cdef public str query_parsed
    cdef public object query_object
    cdef public dict filter
    cdef public dict filter_options
    cdef public list fields
    cdef public list ordering
    cdef public list grouping
    cdef public object having
    cdef public str program_slug
    cdef public bint refresh
    cdef public str tablename
    cdef public bint schema_based
    cdef public str schema
    cdef public str database
    # Query Options:
    cdef str _slug
    cdef public int querylimit
    cdef public dict cond_definition
    cdef public dict _conditions
    cdef public int32_t _limit
    cdef public int32_t _offset
    cdef public dict attributes
    cdef bint _distinct
    cdef public set _typed_filter_keys
    cdef public frozenset _saved_filter_keys
    # Parser Options:
    cdef public dict params
    cdef public dict _query_filters
    # FEAT-184 per-user filtering:
    cdef public object principal
    cdef public object userinfo
    cdef public tuple user_filter_applied
    cdef public list _hierarchy
    cdef int32_t c_length
    cdef bint _paged
    cdef int32_t _page_
    # internal:
    cdef public object _redis
    cdef bint _add_fields
    cdef public dict _qry_options
    cdef public bint _safe_substitution
    cdef public bint string_literal
    cdef public bint supports_regex_filter
    cdef public bint supports_partial_match

    # methods:
    cpdef object sentence(self, str sentence)
    cdef void set_attributes(self)
    cdef void define_conditions(self, object conditions)
    cpdef dict get_query_filters(self)
    cpdef object where_cond(self, dict where)
    cpdef str query(self)
    cpdef bint is_paged(self)
    cpdef str filtering_options(self, str sentence)
    cdef object _get_function_replacement(self, object function, str key, object val)
    cdef object _merge_conditions_and_filters(self, dict conditions)
    cdef bint _handle_keys(self, str key, object val, dict _filter)
    # Synchronous option extractors (replace asyncio.gather overhead):
    cdef void _extract_options(self)
    cdef void _parse_hierarchy_sync(self)
    cdef void _program_slug_sync(self)
    cdef void _query_slug_sync(self)
    cdef void _query_refresh_sync(self)
    cdef void _query_fields_sync(self)
    cdef void _query_limit_sync(self)
    cdef void _offset_pagination_sync(self)
    cdef void _grouping_sync(self)
    cdef void _having_sync(self)
    cdef void _ordering_sync(self)
    cdef void _filter_options_sync(self)
    cdef void _query_filter_sync(self) except *
    cdef void _refuse_saved(self, object keys) except *
    cdef void _refuse_unfaithful(self, object entries) except *
    cdef void _qs_filters_sync(self)
    cpdef void _user_filter_sync(self) except *
    cdef void _col_definition_sync(self)
    cdef void _qry_options_sync(self)
    cdef object _get_redis(self)
