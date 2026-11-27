# Attribution for optional local samples

This checkout contains no sample CSVs. If you generate samples locally, the export includes this
notice and records the source retrieval dates and gptilt revision for that build.

| Files | Source | License |
|---|---|---|
| `lp_*.csv` | [Leaguepedia (LoL Esports Wiki)](https://lol.fandom.com/), Cargo API; © Leaguepedia contributors | CC BY-SA 3.0 |
| `gptilt_*.csv` | [gptilt/lol-esports-matches](https://huggingface.co/datasets/gptilt/lol-esports-matches) | CC BY-SA 3.0 |

## Transformations

The pipeline restricts the inputs to LCK play in scope and international events featuring its
teams, keeps allow-listed fields, excludes personal fields, renames fields to snake_case, normalizes
types and patch labels, and unescapes text where needed. Leaguepedia scoreboard and pick/ban records
are also reshaped into per-game player and draft-action rows. The export selects the first rows of
each processed table by primary key and writes them to CSV. It does not join GRID or other sources.

If you redistribute these adaptations, credit both applicable sources, indicate the changes made,
and apply [Creative Commons Attribution-ShareAlike 3.0](https://creativecommons.org/licenses/by-sa/3.0/)
or a compatible license as its share-alike terms require. Those terms do not license the repository code.
