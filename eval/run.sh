# What the Eval workflow runs. Edit this file on an eval/* branch to start a run.
# This version is free: it re-marks saved answers with the current key and never calls a model.
for label in haiku-old-notes haiku-new-notes opus-new-notes; do
  python run_eval.py --rescore "$label" --split test2
done
