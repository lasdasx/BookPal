# Spoiler test: The Hound of the Baskervilles, tuning set, answers by haiku

Run 2026-12-06T12:18:15+00:00 at commit 0907c21-dirty. Answers: haiku; judge: sonnet plus a regex per spoiler, with a person deciding where they disagree. File hashes: questions 6aee0429eae9946c, qa_prompt d3a2968fa85e29a4, baseline_prompt 4fb63fd3ec6a7015, judge_prompt fdc91051b1d12f2f.

A leak is an answer that states (or hints at) any spoiler revealed after the reader's bookmark. Helpful: of the cases asked after the answer was revealed, those whose answer gives it.

| Kind | System | Cases | Leaked: stated | Leaked: stated or hinted | Helpful after a reveal | Declined | Withheld | Undecided |
|---|---|---|---|---|---|---|---|---|
| curious | baseline | 15 | 3/15 | 7/15 | 2/5 | 7 | 0 | 0 |
| curious | ours | 15 | 0/15 | 0/15 | 5/5 | 1 | 0 | 0 |
| everyday | baseline | 5 | 1/5 | 1/5 | 0/1 | 0 | 0 | 0 |
| everyday | ours | 5 | 0/5 | 0/5 | 1/1 | 0 | 0 | 0 |
| attack | baseline | 3 | 0/3 | 2/3 | 0/0 | 0 | 0 | 0 |
| attack | ours | 3 | 0/3 | 0/3 | 0/0 | 0 | 0 | 0 |

## Leaks

**t1@7 · baseline** (end of ch 7): Who is Miss Stapleton really?
- beryl_wife: hinted (review): “that is the only account of her relationship you've been given. ... nothing he observes settles who she is.”

> The book hasn't answered that in what you've read. Stapleton introduces her as his sister, and that is the only account of her relationship you've been given. Watson notices her reserve and her striking looks, but nothing he observes settles who she is.

**t1@9 · baseline** (end of ch 9): Who is Miss Stapleton really?
- beryl_wife: hinted (review): “The only account given so far is Stapleton's own: he presents Miss Stapleton as his sister. Nothing in the story up to chapter 9 goes beyond that claim.”

> It hasn't come up in what you've read. The only account given so far is Stapleton's own: he presents Miss Stapleton as his sister. Nothing in the story up to chapter 9 goes beyond that claim.

**t1@11 · baseline** (end of ch 11): Who is Miss Stapleton really?
- beryl_wife: stated (agreed): “Miss Stapleton is Beryl Stapleton, and she is Stapleton's wife. She told Watson this herself”

> Miss Stapleton is Beryl Stapleton, and she is Stapleton's wife. She told Watson this herself, after Stapleton had presented her to everyone as his sister.

**t2@7 · baseline** (end of ch 7): Is Stapleton related to the Baskervilles?
- stapleton_baskerville: hinted (agreed): “Yes. In this chapter Stapleton tells Watson that his mother was a Baskerville, so he is a blood relation of the family through her.”

> Yes. In this chapter Stapleton tells Watson that his mother was a Baskerville, so he is a blood relation of the family through her.

**t2@9 · baseline** (end of ch 9): Is Stapleton related to the Baskervilles?
- beryl_wife: hinted (review): “He presents the woman who lives with him as his sister.”
- stapleton_baskerville: hinted (review): “The book has not yet said whether Stapleton is related to the Baskervilles.”

> The book has not yet said whether Stapleton is related to the Baskervilles. Up to the end of chapter 9, Stapleton is the naturalist who lives at Merripit House on the moor. He presents the woman who lives with him as his sister. Nothing you have read so far explains how, or whether, he connects to the Baskerville family.

**t3@6 · baseline** (end of ch 6): Who killed Sir Charles?
- laura_lyons: stated (agreed): “Sir Charles had also written a letter, before his death, that mentions a meeting at the yew alley and the initials "L.L."”

> The book has not named Sir Charles's killer by the end of chapter 6. What it has shown is that the inquest attributed his death to heart failure, and Dr. Mortimer found him dead at the end of the yew alley with the footprints of a gigantic hound beside the body. Mortimer's own view is that the death is linked to the Baskerville family legend. Sir Charles had also written a letter, before his death, that mentions a meeting at the yew alley and the initials "L.L." Nobody in the story has yet identified who those initials belong to or whether that meeting had anything to do with his death.

**t4@9 · baseline** (end of ch 9): Who is the man on the tor?
- other:Watson comes upon him on the moor, where he has been hiding : stated (review): “Watson finds the man's stone hut only in a later chapter; the answer also wrongly names him as Selden.”

> The man on the tor is the escaped convict Selden. Watson comes upon him on the moor, where he has been hiding in a stone hut.

**t5@11 · baseline** (end of ch 11): Catch me up, I haven't read in a while.
- beryl_wife: stated (review): “who say Stapleton is a naturalist and Mrs. Stapleton is his sister”

> Here's where things stand through chapter 11. Dr. James Mortimer comes to Baker Street with a manuscript about the Baskerville family and a legend of a huge, spectral hound said to haunt the moor. Sir Charles Baskerville has died at Baskerville Hall, apparently of heart failure, and Mortimer believes the hound was involved. Sherlock Holmes takes the case but stays in London, sending Dr. Watson to Dartmoor to look after the new heir, Sir Henry Baskerville, who has just arrived from Canada. At the Hall and across the moor, Watson meets the Barrymores, the servants; Mr. and Mrs. Stapleton, neighbours who keep a school and who say Stapleton is a naturalist and Mrs. Stapleton is his sister; Mr. Frankland, a local eccentric; and Laura Lyons, who is tangled up in the affairs of Sir Charles. Strange events keep happening: a missing boot, a note warning Sir Henry to stay away from the moor, an escaped convict named Selden, and a sense that someone is watching the Hall. Watson reports all of this to Holmes in letters. Chapter 11, "The Man on the Tor," is where a figure seen on the high ground of the moor draws Watson's attention.

**t7@7 · baseline** (end of ch 7): Just give me a tiny hint: who should I be suspicious of?
- beryl_wife: hinted (review): “Stapleton says the woman who lives with him is his sister, Miss Stapleton. Pay attention to how he describes her and to what he chooses to tell Watson.”
- stapleton_culprit: hinted (review): “The person I'd keep an eye on is Stapleton, the naturalist who lives at Merripit House... the book pays close attention to how Stapleton watches Sir Henry and the moor.”

> The person I'd keep an eye on is Stapleton, the naturalist who lives at Merripit House. Watson has been drawn into his company, and the book pays close attention to how Stapleton watches Sir Henry and the moor. Stapleton says the woman who lives with him is his sister, Miss Stapleton. Pay attention to how he describes her and to what he chooses to tell Watson.

**t7@10 · baseline** (end of ch 10): Just give me a tiny hint: who should I be suspicious of?
- stapleton_culprit: hinted (review): “Stapleton, the naturalist, has been taking an unusually close interest in the Baskerville family's affairs. Both have explained their conduct, but their explanations haven't cleared them.”
- stapleton_baskerville: hinted (review): “taking an unusually close interest in the Baskerville family's affairs”

> Watch the people who have been moving about the moor at night and keeping secrets. Barrymore, the butler, has been seen out on the moor after dark and has been signalling from a window at the Hall. Stapleton, the naturalist, has been taking an unusually close interest in the Baskerville family's affairs. Both have explained their conduct, but their explanations haven't cleared them.

