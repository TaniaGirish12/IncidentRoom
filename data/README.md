# Data

Every `hdfs_*` file here is a small subset of **LogHub HDFS_v1**, <https://github.com/logpai/loghub>
(Zenodo record 8196385). `manifest.json` holds the checksum, seed and split sizes.
`scripts/prepare_data.py` rebuilds the files from the full archive.

| File | Use |
|---|---|
| `hdfs_train.csv.gz`, `hdfs_dev.csv.gz` | Fit the detector; choose its threshold |
| `hdfs_heldout.log` and labels | 200 blocks, raw lines, used only for evaluation |
| `hdfs_natural.csv.gz` | 20,000 random blocks at the natural anomaly rate |
| `hdfs_demo.log` and labels | 40 other blocks for the demonstration |

A label says a block is normal or anomalous. It never says why. The application does not read label files.
HDFS timestamps carry no zone. We import them as UTC, which is an assumption and not a documented fact.

## Licence notice (required in every copy)

LICENSE OF LOGHUB

The datasets are freely available for research or academic work, subject to 
the following condition: For any usage or distribution of the loghub datasets,
please refer to the loghub repository URL (https://github.com/logpai/loghub)
and cite the following loghub paper where applicable.

Jieming Zhu, Shilin He, Pinjia He, Jinyang Liu, Michael R. Lyu. Loghub: A Large 
Collection of System Log Datasets for AI-driven Log Analytics. In ISSRE, 2023.

The above license notice shall be included in all copies of the datasets.
