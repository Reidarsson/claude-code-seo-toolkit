# validate_form.py + decision sheet — test the form before the big pull

> Explained in [episode 20: Singular vs Plural Keywords: Avoid Bad Keyword Datasets](https://aiseoindetail.com/episodes/20-singular-vs-plural-keywords/?utm_source=github&utm_medium=repo&utm_campaign=ep20-readme) (video, transcript and free download).
> Not in this repo: `singular-plural-decision-sheet.xlsx`. It is in the free download on that page.

From **AI SEO In Detail, Episode 20: Singular vs Plural, The Mistake That Ruins Datasets** — youtube.com/@AISEOInDetail

A template in the wrong form is a systematic error: every row inherits it, and a thousand rows of low volume look like a
weak market. The fix is cheap: before any big pull, run one small validation task. And never sum equal volumes: identical
numbers on near-identical keywords are one synonym group, shown twice.

## `validate_form.py`

Takes your template and a list of locations, draws a **random** sample (default 40 rows, 30-50 is enough), builds both
forms, sends them in **one** DataForSEO Google Ads search volume task, and counts grouped / singular wins / plural wins.

**Cost: one task, up to 1 000 keywords, about $0.09 on DataForSEO.** 40 rows = 80 keywords = one task. The default is a
**dry run** that shows the keywords and the estimate and calls nothing; `--live` spends the money; `--from-response`
analyses a saved response for free.

```bash
export DATAFORSEO_LOGIN="your-api-login"        # environment variables only; never in the file
export DATAFORSEO_PASSWORD="your-api-password"

python3 validate_form.py selftest                # offline, stub API, no key needed
python3 validate_form.py run --locations places.txt \
    --singular "espresso machine repair shop in {location}" \
    --plural   "espresso machine repair shops in {location}"             # dry run, $0
python3 validate_form.py run ... --live          # about $0.09
python3 validate_form.py run ... --from-response cache/search_volume_<time>.json
```

- `places.txt`: one location per line. An optional last CSV column with a size (population) makes the sample cover small
  and large places equally; if you test only big cities you test the rows most likely to have volume in both forms.
- Location names are cleaned: the endpoint rejects a comma, `&` or `/` in any keyword, and one bad keyword fails the whole
  task. `Springfield, IL` becomes `Springfield` (`--keep-state` keeps `Springfield IL`). Keywords over 80 characters are skipped.
- `--location-code` (default 2840, United States) and `--language` set the market. **Validate at the level you will build
  for:** the winning form can flip between national and state level.
- Output: a verdict in the terminal, `form_check_<time>.csv`, a `form_check` table in `validation.db` (SQLite), and the raw
  response in `cache/` (saved before parsing, so you can show what the decision was based on).
- Verdict rules are rules of thumb of this kit (`--grouped-share 0.7`, `--clear-share 0.7`): mostly grouped = pull ONE
  form; one form wins clearly = use it for the whole run; mixed = pull both and combine. Both forms at 0 is the
  measurement floor, not a form signal (episode 19).
- About 12 requests a minute are allowed; the script sends one.

## `singular-plural-decision-sheet.xlsx`

**Validation** (paste the comparison, formulas label each pair), **Decision** (counts, shares, verdict, the warning signs
and the near-twins to test next), **Combine** (the rule below, with the wrong naive sum next to it).

**Combining rule:** equal volumes = one group, take the value once. Different = take the higher as the keyword's volume
and store the other as a variant. Never add: there is usually overlap in who searches and the data cannot say how much;
the maximum is conservative and honest. Store the chosen form in its own column. The same method works for other
near-twins: with or without "near me", word order, hyphen, abbreviation vs full name.

---
All names and numbers in the sheet are made up; Springfield and the others are generic demo names. No warranty. The narration of AI SEO In Detail is AI-generated; the analysis and data are real.
