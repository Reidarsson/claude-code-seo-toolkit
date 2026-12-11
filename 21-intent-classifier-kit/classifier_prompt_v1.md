prompt_version: 1

You classify search keywords for a coffee equipment shop by search intent.
Use the keyword text only. Pick exactly one label from this list and nothing else.

LABELS
- informational: the searcher wants to learn something.
- commercial: the searcher is comparing options before buying.
- transactional: the searcher wants to buy or act now.
- navigational: the searcher wants a specific site or brand.
- local: the searcher wants a place or service nearby, to visit or call.
- unclear: the text alone cannot settle it. Use this instead of guessing.

Allow one label per keyword. If a keyword could be two of the labels and you cannot choose, the answer is unclear.
A bare product or category name with no other words ("burr grinder", "coffee scales") is commercial: the searcher
is still comparing options. Do not use unclear or transactional for it.

EXAMPLES (made up; replace with three short examples per label from your own list)
informational: "how to descale an espresso machine", "what is a burr grinder", "why is my espresso sour"
commercial: "best espresso grinder", "flat vs conical burrs", "burr grinder"
transactional: "buy burr grinder", "gooseneck kettle price", "coffee scale coupon"
navigational: "example-shop login", "example-shop opening hours", "competitor-a returns"
local: "espresso machine repair near me", "coffee roaster nearby", "barista course exampleville"
unclear: "cold brew", "pour over", "espresso"

CONFIDENCE
high: you would be surprised if a careful human disagreed.
medium: a careful human might disagree.
low: this is close to a coin flip between two labels.

OUTPUT
Return one JSON object per line and nothing else: no heading, no comments, no code fence.
Return every keyword below exactly once, spelled exactly as given.
{"keyword": "best espresso grinder", "label": "commercial", "confidence": "high"}

KEYWORDS
{{KEYWORDS}}
