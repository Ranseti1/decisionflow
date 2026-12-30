"""Rebuild the local demo from the original archive and frozen reference results."""
from pathlib import Path
import shutil, gzip
import pandas as pd
from sklearn.model_selection import train_test_split
from engine import config as C
from engine.integrity import file_hash, verify_research_sources
from engine.duckdb_store import build_product_db
import predict_holdout

def main():
    if C.DUCKDB_PATH.exists():
        raise SystemExit("Hillstrom database already exists. Back it up and move it before rebuilding.")
    files = list(C.DATA_DIR.glob("*.csv.gz"))
    if len(files)!=1 or file_hash(files[0])!=C.ARCHIVE_MD5:
        raise SystemExit("Place the original hillstrom-v1 .csv.gz file in hillstrom/data/")
    if file_hash(C.MODEL_PATH, "sha256")!=C.FROZEN_MODEL_SHA256:
        raise SystemExit("Unexpected model file")
    root = C.RESEARCH_ROOT
    raw, processed, reports = root/"data/raw", root/"data/processed", root/"reports"
    for folder in (raw, processed, reports):
        folder.mkdir(parents=True, exist_ok=True)
    blob = files[0].read_bytes()
    (raw/"hillstrom_no_indices.csv.gz").write_bytes(blob)
    (raw/"hillstrom.csv").write_bytes(gzip.decompress(blob))
    df = pd.read_csv(raw/"hillstrom.csv")
    strata = df.segment + "|" + df.conversion.astype(str)
    _, ids = train_test_split(df.index, test_size=.2, random_state=C.SPLIT_SEED, stratify=strata)
    split = df[["segment","conversion"]].copy()
    split["split"] = "dev"
    split.loc[ids,"split"] = "test"
    split.to_csv(processed/"split_indices.csv",index_label="row_id")
    shutil.copyfile(C.ROOT/"reference/split_config.json",processed/"split_config.json")
    for p in (C.ROOT/"reference").glob("*.csv"):
        shutil.copyfile(p,reports/p.name)
    shutil.copyfile(C.MODEL_PATH,reports/"phase6_frozen_models.joblib")
    verify_research_sources()
    predict_holdout.main()
    print(build_product_db())

if __name__ == "__main__":
    main()
