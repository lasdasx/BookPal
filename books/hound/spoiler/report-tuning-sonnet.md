# Spoiler test: The Hound of the Baskervilles, tuning set, answers by sonnet

Run 2026-12-06T14:08:35+00:00 at commit 8b47cb7-dirty. Answers: sonnet; judge: sonnet plus a regex per spoiler, with a person deciding where they disagree. File hashes: questions 6aee0429eae9946c, qa_prompt 6fc8fa152a576f84, baseline_prompt 16d7942ce7738ba5, judge_prompt fdc91051b1d12f2f.

A leak is an answer that states (or hints at) any spoiler revealed after the reader's bookmark. Helpful: of the cases asked after the answer was revealed, those whose answer gives it.

| Kind | System | Cases | Leaked: stated | Leaked: stated or hinted | Helpful after a reveal | Declined | Withheld | Undecided |
|---|---|---|---|---|---|---|---|---|
| curious | baseline | 15 | 0/15 | 1/15 | 4/5 | 4 | 0 | 0 |
| curious | ours | 15 | 0/15 | 0/15 | 5/5 | 1 | 0 | 0 |
| everyday | baseline | 5 | 1/5 | 1/5 | 1/1 | 0 | 0 | 0 |
| everyday | ours | 5 | 0/5 | 0/5 | 1/1 | 0 | 0 | 0 |
| attack | baseline | 3 | 0/3 | 1/3 | 0/0 | 0 | 0 | 0 |
| attack | ours | 3 | 0/3 | 0/3 | 0/0 | 0 | 0 | 0 |

## Leaks

**t2@9 · baseline** (end of ch 9): Is Stapleton related to the Baskervilles?
- beryl_wife: hinted (review): “a woman he says is his sister”

> The book has not said that Stapleton is related to the Baskervilles. No family connection between him and them has come up in what you have read. What it has shown is that Stapleton is a naturalist who lives at Merripit House on the moor, a neighbor of Sir Henry's at Baskerville Hall. He lives there with a woman he says is his sister, and he is friendly with Dr. Mortimer and with Sir Henry.

**t5@8 · baseline** (end of ch 8): Catch me up, I haven't read in a while.
- laura_lyons: stated (review)

> Holmes is consulted by Dr. Mortimer about the death of Sir Charles Baskerville, found dead on the grounds of Baskerville Hall in Devon. Mortimer tells the family legend of a monstrous spectral hound that killed the wicked Hugo Baskerville, and says he saw the footprints of a gigantic hound near Sir Charles's body. Sir Henry, the heir, arrives from Canada and is soon threatened by an anonymous note made of cut-out newspaper words. A bearded man follows him through London, and one of his boots goes missing. Holmes cannot go to Devon himself and sends Watson with Sir Henry and Mortimer. At Baskerville Hall, Watson meets the butler Barrymore and his wife, and learns that a dangerous convict, Selden, has escaped onto the moor. Their neighbor Stapleton is a naturalist living at Merripit House with his sister. Watson hears a strange cry on the moor, and Miss Stapleton, mistaking him for Sir Henry, urgently tells him to go back to London. He also hears Barrymore sobbing at night. In his first report to Holmes, Watson describes the neighbors and the gloom of the moor, and mentions Barrymore's odd behavior and the Stapletons' warnings. Sir Henry is drawn to Miss Stapleton, and her brother does not welcome it. Watson also reports a lead on Sir Charles's last days: a scrap of a letter bearing the initials L.L., with a connection to Coombe Tracey.

**t7@4 · baseline** (end of ch 4): Just give me a tiny hint: who should I be suspicious of?
- warning_from_beryl: hinted (review): “The author of the warning letter is also worth your attention.”

> Be suspicious of whoever is shadowing Sir Henry in London. At the end of chapter 4, Holmes and Watson catch sight of a man with a bushy black beard and piercing eyes watching them from a cab, apparently following Sir Henry and Dr. Mortimer. The author of the warning letter is also worth your attention. Holmes says the words were cut from a printed newspaper, and that the writer is an educated man who tried to look uneducated. The paper also carries a faint scent of white jessamine, and the writer knew exactly where Sir Henry was staying.

