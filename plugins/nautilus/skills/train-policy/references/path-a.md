# Path A, step by step

Read this on Path A when the trainer cannot read the dataset itself: these steps capture
both specs and render the script that replaces its dataloader.

**A1. Check the container.** `docker inspect -f '{{.Config.Image}}' <c>` must show
the *policy* image. If the spec names `training.policy_class`,
`docker exec <c> python3 -c "import <dotted>"` exits 0; if it names
`training.requires`, the container's versions satisfy it.

**A2. Capture the dataset spec** into `mcp/nautilus/specs/datasets/<name>.json`.
Read `references/dataset-modes.md` first: the capture call, each reader's
options, and the sources out of scope. Print `download_cmd` for the user to run.

**A3. Capture the policy's training block** from one real batch of its loader:

```
python3 scripts/write_training_block.py --repo-root <policy repo> \
  --spec mcp/nautilus/specs/policies/<policy>.json \
  --container <c> --framework pytorch|jax
```

Exit 3: the entry script or factory is unresolved. If it prints candidates, ask
which one the trainer calls and re-run with `--factory <dotted>`. Exit 2: the
container probe failed; `error` holds its message.

**A4. Render the training script**, once each `batch_schema` matches real data
(the dataset's, one record its reader yields; the policy's, one native batch) in
every key, dtype and shape, `null` where a dim varies:

```
python3 lib/train-generator/render_train_script.py \
  --policy-spec <policy spec> --dataset-spec <dataset spec> \
  --p-repo-root <policy repo> --out <policy repo>/scripts/train_<source>.py
```

Read `references/hydra-mode.md` only if the entry script carries `@hydra.main`.
If the schemas cannot be reconciled it raises `MapperUnsolvable` and writes
nothing: give the user its message and `diff_report` verbatim and stop.
`references/mapping-rules.md` lists what it can express.

**A5. Check the data.** The container shows it at `mount_point` and, for LeRobot,
imports `lerobot` (`pip install` it there if not).
