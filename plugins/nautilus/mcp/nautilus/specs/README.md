# Specs

Three directories that look alike and are not.

## `benchmarks/`

Registry data. `get_benchmark_spec` reaches these files and only these, by way
of the `spec:` field of an entry in `../data/benchmarks.yaml`; a JSON file
dropped here without an entry pointing at it is unreachable, and CI fails on it.

`_schema.json` is a **symlink** to
`skills/package-benchmark/assets/benchmark-spec.schema.json`. That schema is
what `package-benchmark` validates a freshly captured spec against, and a
registry holding its specs to a different one is how the two drift apart. One
file, two names.

Registry specs must additionally carry a `provenance` block — optional in the
schema, required by `lib/ci/validate_registry.py`. A skill that just captured a
spec was present at the capture; a reader of the registry was not, and has no
other way to ask which values were measured and which were reasoned to.
`provenance.derived` is that answer, one entry per field with the rule that
filled it, and CI prints every one of them so an inference cannot accumulate
quietly.

## `benchmarks/unmigrated/`

Captures from 2026-04-26 that could not be carried into the v2 schema without
inventing the fields the v1 format never recorded — image origin and colour
order, control rate, state component ordering, a second task to check against.
They are kept because they contain real measurements that whoever re-introspects
those images should check their own capture against, and deleted work is worse
than shelved work.

Nothing reads this directory. Each corresponding registry entry carries a
`spec_absent_reason` naming the file and the missing fields.

## `datasets/`

`_schema.json` plus one worked example, both for `train-policy`'s dataset specs.
Not registry data; no tool serves them.

## `policies/`

`_schema.json` only. It describes a repo-local
`<repo>/.nautilus/policy-spec.json`, which `train-policy` writes and validates.
There is no policy registry and no tool reads this directory — see
`../../README.md` for why the policy half was removed. The schema lives here
because `train-policy` resolves it from this path; moving it would break that
for no gain.
