---
id: F006
query_id: Q006
type: read
intent: "Which stored child settings can the request body influence?"
executed_at: 2026-12-28T16:57:15Z
duration_ms: 0
parent_id: null
depth: 0
---

# F006 — request conditions can inject remote and worker

## Summary

Request conditions are merged under each child, and "remote" and "worker" are popped from the merged result. When the stored child does not define them, a request body can set them and choose the host:port that receives the child query. Hooks in conditions are rejected; remote and worker are not.

## Citations

- path: `querysource/queries/multi/__init__.py`
  lines: 685-691
  symbol: `MultiQS.query`
  excerpt: |
                    query = {**conditions, **query}
                    # FEAT-101: detect remote execution directive and resolve worker.
                    # Pop remote/worker keys BEFORE passing to ThreadQuery so they
                    # never reach QueryObject or any database driver.
                    is_remote = query.pop("remote", False)
                    worker_addr = query.pop("worker", None)
                    # Also pop tenant key so it doesn't reach QueryObject or database driver

- path: `querysource/queries/multi/__init__.py`
  lines: 678-681
  symbol: `MultiQS.query`
  excerpt: |
                    if _declares_hooks(conditions):
                        raise DriverError(
                            f"{name}: 'pre-hook'/'post-hook' cannot be passed as request conditions"
                        )

- path: `querysource/queries/multi/sources/executors.py`
  lines: 224
  symbol: `RemoteExecutor.execute`
  excerpt: |
                logger.warning("Remote query %r runs without principal propagation", name)

## Notes

Affects session callers too. Reproduced in-process with fakes on 2026-12-28. For a plain slug, slug, tenant, files and sources can be injected as well. A remote child also loses the principal.
