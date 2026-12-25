# Station Road Network Similarity

Compare walking networks around 615 stations in Tokyo. The analysis selects eight of 29 indicators and calculates cosine similarity for all 188,805 station pairs.

## Run the analysis

Use Python 3.12 and a POSIX shell in the repository root. The station data are included. Choose a new output directory for each run.

```sh
python -m venv .venv && . .venv/bin/activate
python -m pip install -r requirements.txt
python -m paper1.walk_analysis --output results-walk
python -m paper1.walk_verify analysis results-walk
```

The check should report 615 stations and 188,805 pairs. Open `results-walk/top10.tsv` to see the ten most similar stations for each station.

## Explore the results

- [Reproduce the tables and figures](REPRODUCE.md), check the six example pairs or fit distance models.
- [Measure saved walking networks](EXTENSION.md), compare park access conditions or calculate road lengths inside the reconstruction district.
- Review the [methods](METHODS.md), [verification criteria](VERIFICATION.md) and [available data](DATA_AVAILABILITY.md).

## Credits and reuse

Noboru Otsuka developed the analysis code. Kayoko Yamamoto collaborated on the research and supervised it at The University of Electro-Communications, Japan.

See [citation details](CITATION.cff), [software and data licences](LICENSING.md) and [source credits](SOURCE_NOTICES.md). The code uses the MIT License. OSM-derived databases are available under ODbL 1.0, © OpenStreetMap contributors. Station and district data have separate terms.
