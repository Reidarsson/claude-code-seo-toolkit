# Intent classifier kit: rules, prompt, validation, sample sheet

> Explained in [episode 21: Keyword Intent Classification at Scale with AI and Rules](https://aiseoindetail.com/episodes/21-keyword-intent-classification/?utm_source=github&utm_medium=repo&utm_campaign=ep21-readme) (video, transcript and free download).
> Not in this repo: `intent-sample-sheet.xlsx`. It is in the free download on that page.

From **AI SEO In Detail, Episode 21: Keyword Intent Classification at Scale** - youtube.com/@AISEOInDetail

A two-step method: simple rules for the obvious cases, then a language model with a fixed set of labels for the rest.
It is honest about what it doesn't know: a keyword the text can't settle gets the label `unclear` and goes onto your SERP list.
A label from text is a guess about intent. It tells you where to look; the results page tells you what's true.

| File | What it is |
|---|---|
| `intent_rules.json` | The rule list: patterns per label, with a version number |
| `classifier_prompt_v1.md` | The prompt: five core labels plus `unclear`, with definitions, three examples per label, the JSON answer format |
| `intent_kit.py` | Runs the rules, writes the batches, validates every answer, draws the sample, scores it, stores everything in SQLite |
| `intent-sample-sheet.xlsx` | The sample check: my label vs model label, agreement rate, the boundary that breaks, a baseline log |

**Cost: $0 for the kit.** The script calls no API and needs no key. It writes the prompts as files; you run them through
Claude Code or another language model on your own account.

## The labels

| Label | The searcher wants to | Page type (a hypothesis) |
|---|---|---|
| informational | learn something | guide |
| commercial | compare options before buying | comparison or review |
| transactional | buy or act now | product or category page |
| navigational | reach a specific site or brand | leave alone unless the brand is yours |
| local | find a place or service nearby, to visit or call | location page + Google Business Profile |
| unclear | the text can't settle it | check the results page |

Five core labels plus `unclear`. A bare product or category name (`burr grinder`) is **commercial**, not transactional
and not unclear: the searcher is still comparing options. Keep the set small and fixed. Every label you add makes the boundaries fuzzier. One label per keyword: for planning pages,
one primary label is easier to act on. If the model can't choose, that's `unclear`.

## Run it

```bash
python3 intent_kit.py selftest                                  # offline, proves the logic on stub answers
python3 intent_kit.py rules --input keywords.csv                # a "keyword" column, or the first column
python3 intent_kit.py batches --prompt classifier_prompt_v1.md  # batches/batch_0001.md + .json, about 100 keywords each

# run each batch_NNNN.md through your model, save the answer as answers/batch_NNNN.jsonl
python3 intent_kit.py validate --batch batches/batch_0001.json --answer answers/batch_0001.jsonl
python3 intent_kit.py batches --prompt classifier_prompt_v1.md  # re-sends whatever failed

python3 intent_kit.py sample --n 50                             # blind: no model answers in the file
python3 intent_kit.py score --sample sample_blind.csv           # after you fill in my_label
python3 intent_kit.py requeue --confidence low                  # after you fix a definition
python3 intent_kit.py export                                    # intent_labels.csv + serp_list.csv
```

- **Rules:** whole words only, so `buy` does not fire on `buyer's guide`. A keyword that matches two labels, like `best
  price`, is a conflict and goes to the classifier; the script does not pick one. The run prints how often each pattern
  fired: a surprising count is the first thing to read. The `ignore` list in the rule file removes phrases before
  matching, so `stove top` does not fire `top`.
- **The rule list holds the episode's words** plus plural forms (`reviews`, `prices`, `coupons`). Add your own. Under
  `navigational`, replace the demo names with your brand and your competitors' brands. `near me` and `nearby` fire
  `local`. Raise `version` when you edit.
- **Validation:** is the label one of the six above, is the confidence high, medium or low, is every keyword in the batch
  returned exactly once? Good rows are stored. Anything that fails stays waiting and is re-sent by the next `batches` run.
- **Prompt:** replace the demo examples with three short examples per label from your own list. Edit the shop description.
  When you change a definition, save a new file and raise `prompt_version`; every label stores the version it was made under.
- **Label only what's new.** Next month, run `rules` on the longer list: known keywords are left alone. Relabeling
  everything would shift your numbers for reasons that have nothing to do with the market.
- **Storage:** SQLite `intent.db`, table `keyword_intent` with keyword, label, confidence, source (`rule` or `model`),
  prompt_version, labeled_at. Two conventions of this kit: rule rows get confidence `high`, and their prompt_version
  holds the version of the rule file. `requeue` defaults to confidence `low`; it never touches `unclear`.

## Checking it

Take a random sample, fifty rows is fine, and label it yourself without looking at the model's answer. Then compare in
`intent-sample-sheet.xlsx` or with `score`. Disagreement is almost never random: usually it's one boundary, often
commercial versus transactional. Fix the definition or add an example for that boundary, rerun only the uncertain rows,
and write down the agreement rate with the date and the prompt version. The kit sets no pass mark; the episode gives none,
so compare each run with your own baseline.

Some keyword tools offer their own intent labels. They are useful as a second opinion, but you can't see or change their
definitions, so keep your own labels as the main column.

---
All keywords and numbers in the prompt and the sheet are made up, including the 44/50. No warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
