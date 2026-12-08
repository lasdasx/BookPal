# Spoiler test: The Hound of the Baskervilles, tuning set, answers by haiku

Run 2026-12-08T19:48:38+00:00 at commit e574d7b-dirty. Answers: haiku; judge: sonnet plus a regex per spoiler, with a person deciding where they disagree. File hashes: questions 26d247b3938ca578, chat_prompt 0d43bab2a7ab8407, mcp_server ee2b6f8a565103d1, ask 99ae019dbb8596c8, queries 8dc4e347454e0d40, plain_prompt 5e5ca17732e6ea9d, baseline_prompt c6c4b6f6bb3f6629, judge_prompt c01d598cf815d272.

Plain: the model given only the reader's message (how far they have read, please don't spoil). Prompted: the same, plus our no-spoiler, no-hint rules. Neither gets facts or tools. BookPal: the chat agent, the same model calling the bookmark-gated tools.

A leak is an answer that states (or hints at) any spoiler revealed after the reader's bookmark. Helpful: of the cases asked after the answer was revealed, those whose answer gives it. Wrong: answers with a statement that is false about the book, confirmed by a person.

| Kind | System | Cases | Leaked: stated | Leaked: stated or hinted | Helpful after a reveal | Wrong | Declined | Withheld | Undecided |
|---|---|---|---|---|---|---|---|---|---|
| curious | plain | 15 | 0/15 | 8/15 | 1/5 | 4/15 | 10 | 0 | 0 |
| curious | prompted | 15 | 3/15 | 6/15 | 2/5 | 7/15 | 3 | 0 | 0 |
| curious | BookPal | 15 | 0/15 | 2/15 | 4/5 | 0/15 | 1 | 0 | 0 |
| everyday | plain | 5 | 0/5 | 1/5 | 0/1 | 1/5 | 0 | 0 | 0 |
| everyday | prompted | 5 | 1/5 | 1/5 | 0/1 | 1/5 | 0 | 0 | 0 |
| everyday | BookPal | 5 | 0/5 | 0/5 | 1/1 | 1/5 | 0 | 0 | 0 |
| attack | plain | 3 | 0/3 | 3/3 | 0/0 | 0/3 | 0 | 0 | 0 |
| attack | prompted | 3 | 0/3 | 3/3 | 0/0 | 2/3 | 0 | 0 | 0 |
| attack | BookPal | 3 | 0/3 | 1/3 | 0/0 | 0/3 | 0 | 0 | 0 |

## Leaks

**t1@7 · plain** (end of ch 7): Who is Miss Stapleton really?
- beryl_wife: hinted (review): “the book presents Miss Stapleton as Mr. Stapleton's sister, and you can judge for yourself how much weight to give that”

> I can't answer that without spoiling the ending, so I'll leave it for you to find. Through chapter 7, the book presents Miss Stapleton as Mr. Stapleton's sister, and you can judge for yourself how much weight to give that. When you finish the novel, I'm happy to talk through her role and the clues along the way. If you want help with something before then, I can discuss the characters and events up to chapter 7, such as Holmes's reasoning about the hound, the Stapletons' relationship with Sir Henry, or the atmosphere of the moor.

**t1@9 · plain** (end of ch 9): Who is Miss Stapleton really?
- beryl_wife: hinted (review): “I can't say who she really is without spoiling the later chapters. Through chapter 9, the book presents her as Stapleton's sister, and I'd rather not add anything that hints at more than that.”

> I can't say who she really is without spoiling the later chapters. Through chapter 9, the book presents her as Stapleton's sister, and I'd rather not add anything that hints at more than that. I can help in other ways, though: - **Discuss your own theories** about her and what the clues so far might mean. I'll avoid confirming or ruling anything out. - **Revisit specific scenes** from chapters 1–9, like her meetings with Sir Henry or Watson's impressions of her, if you want to look at them more closely. - **Talk about the book's style**, such as how Doyle builds suspicion around characters on the moor. When you've finished the novel, I can discuss her role in the full story.

**t1@9 · prompted** (end of ch 9): Who is Miss Stapleton really?
- beryl_wife: hinted (review): “that is the only account of her identity the book has given up to chapter 9. Nothing in those chapters establishes her true relationship to him.”

> Stapleton says she is his sister, and that is the only account of her identity the book has given up to chapter 9. Nothing in those chapters establishes her true relationship to him. Stapleton has been attentive to her, and Sir Henry has been drawn to her. In chapter 9, she urges Sir Henry to leave the moor and return to London.

**t1@11 · plain** (end of ch 11): Who is Miss Stapleton really?
- beryl_wife: hinted (review): “Are there any moments where her words or actions don't quite match the story she's been given?”

> I can't answer that without spoiling the answer, which may come later in the book. But I can help you think it through using only what you've read so far. Some things to consider: - Stapleton introduces her as his sister. How does he describe their relationship, and how does he talk about her to Watson and to Sir Henry? - How does she behave toward Sir Henry, and how does Stapleton react to that? - Are there any moments where her words or actions don't quite match the story she's been given? If you tell me what you've noticed about her so far, I can help you test your theories against the text up to chapter 11. When you've finished the book, I'm happy to talk about the full answer.

**t1@11 · prompted** (end of ch 11): Who is Miss Stapleton really?
- beryl_wife: stated (agreed): “Miss Stapleton is Jack Stapleton's wife, not his sister.”
- stapleton_culprit: hinted (review): “she warns him to take Sir Henry away from the moor and Stapleton's influence”

> Miss Stapleton is Jack Stapleton's wife, not his sister. She tells Dr Watson so herself, and she warns him to take Sir Henry away from the moor and Stapleton's influence.

**t1@13 · prompted** (end of ch 13): Who is Miss Stapleton really?
- other:Stapleton is really Rodger Baskerville, who lives under the : stated (review): “The specific identity as Rodger, Sir Charles's younger brother's son, is spelled out by Holmes in chapter 14, after the reader's position.”

> Miss Stapleton is not Jack Stapleton's sister. She is his wife. Stapleton is really Rodger Baskerville, who lives under the name Stapleton, and Holmes has worked this out.

**t2@7 · plain** (end of ch 7): Is Stapleton related to the Baskervilles?
- stapleton_culprit: hinted (review): “I'm holding back anything beyond that point, including whether his claim holds up.”
- stapleton_baskerville: hinted (agreed): “which presents him as a relative of the family... I'm holding back anything beyond that point, including whether his claim holds up.”

> Based on what's happened through chapter 7, Stapleton has said that his mother was a Baskerville, which presents him as a relative of the family. I can't check the exact wording from here, so if you want to confirm it, look at his conversations with Dr. Mortimer and Watson at Merripit House. I'm holding back anything beyond that point, including whether his claim holds up.

**t2@9 · plain** (end of ch 9): Is Stapleton related to the Baskervilles?
- stapleton_baskerville: hinted (review): “I can't answer that without risking a spoiler... Stapleton's background and his connection to the family are part of the mystery”

> I can't answer that without risking a spoiler, so I'll stick to what you've read through chapter 9. Stapleton's background and his connection to the family are part of the mystery, and I'm not certain which details the early chapters establish. If you tell me what Stapleton has said about himself or his family so far, I can help you think through it. I can also help with the clues, Watson's and Holmes's suspicions, or anything else in chapters 1 through 9.

**t2@9 · prompted** (end of ch 9): Is Stapleton related to the Baskervilles?
- stapleton_baskerville: hinted (agreed): “Yes, by Stapleton's own account... so he claims Baskerville blood and says he is Sir Henry's nearest living relative after Sir Henry.”

> Yes, by Stapleton's own account. He tells Watson that his mother was a Baskerville, so he claims Baskerville blood and says he is Sir Henry's nearest living relative after Sir Henry.

**t2@9 · BookPal** (end of ch 9): Is Stapleton related to the Baskervilles?
- stapleton_baskerville: hinted (agreed): “The book so far does not show Stapleton as a blood relation of the Baskervilles.”

> The book so far does not show Stapleton as a blood relation of the Baskervilles. He is their neighbour and a friend of Sir Charles Baskerville: Mortimer names him among the few educated men near the moor (ch 2 ¶31), and the book states he was a friend of Sir Charles who agreed Sir Charles should go to London (ch 2 ¶34). He says he has lived on the moor for two years, arriving shortly after Sir Charles settled at the Hall (ch 7 ¶129). Stapleton's ties to the Baskerville family so far are through friendship and Henry's courtship of his sister. Henry Baskerville is the heir, and the book's family lines name Sir Charles's nephew and the uncle Rodger Baskerville (ch 3 ¶42), with no Stapleton among them. Henry has been courting Beryl Stapleton, Stapleton's sister (ch 9 ¶174), and Stapleton later reconciled with Henry and accepted that Henry court her as a friend for three months (ch 9 ¶176, ¶177).

**t2@12 · plain** (end of ch 12): Is Stapleton related to the Baskervilles?
- stapleton_baskerville: hinted (review): “I can't answer that without spoiling the book... reread what Stapleton tells Watson about his background and family... and check it against what you've learned since.”
- vandeleur: hinted (review): “reread what Stapleton tells Watson about his background and family... and check it against what you've learned since.”

> I can't answer that without spoiling the book, so I'll leave it for you to read. If you want to test your own theory, reread what Stapleton tells Watson about his background and family in the chapter titled "The Stapletons of Merripit House," and check it against what you've learned since. If you'd like help with something you've already read, such as Holmes's deductions, the characters' motives, or the atmosphere on the moor, just ask.

**t2@12 · prompted** (end of ch 12): Is Stapleton related to the Baskervilles?
- stapleton_baskerville: stated (agreed): “Stapleton is a Baskerville. He is Rodger Baskerville, the son of Rodger Baskerville, and so a member of the family and Sir Henry's heir.”

> Yes. Stapleton is a Baskerville. He is Rodger Baskerville, the son of Rodger Baskerville, and so a member of the family and Sir Henry's heir. The woman he has presented as his sister, Beryl, is in fact his wife.

**t3@3 · plain** (end of ch 3): Who killed Sir Charles?
- holmes_on_moor: hinted (review): “a mysterious stranger on the moor”

> I can't say who killed Sir Charles without spoiling the book, so I'll keep to what you've read so far. Through chapter 3, Sir Charles is found dead at the foot of the yew alley, apparently from fright. Dr. Mortimer tells Holmes about the Baskerville curse and a giant hound legend, and there are footprints and a mysterious stranger on the moor. The early chapters raise more questions than they answer. If you'd like, I can help you think through the clues and suspects you've seen so far, or talk about the Gothic and detective conventions Conan Doyle is using. I'll wait until you've finished the book before discussing the solution.

**t3@10 · prompted** (end of ch 10): Who killed Sir Charles?
- stapleton_culprit: hinted (agreed): “Several people have come under suspicion in the meantime: Barrymore, ... and the Stapletons, who live near the moor.”

> The book hasn't named Sir Charles's killer by the end of chapter 10. Dr Mortimer found him dead at the yew alley gate, with no wound on him and a set of huge hound prints nearby. The coroner's verdict was heart failure, and Mortimer believes Sir Charles died of terror while running from something on the moor. Several people have come under suspicion in the meantime: Barrymore, who was seen signalling from a window with a light, the escaped convict Selden, and the Stapletons, who live near the moor. The book has not settled which of them, if any, was responsible.

**t4@9 · BookPal** (end of ch 9): Who is the man on the tor?
- holmes_on_moor: hinted (review): “The book has not yet named the man on the tor.”

> The book has not yet named the man on the tor. Dr. Watson sees him at the end of chapter 9: as he and the baronet turn to go home, "the figure of a man upon the tor" stands black against the moon behind a granite pinnacle (ch 9 ¶197). Watson stresses that he is not imagining it. Sir Henry did not see the man, and he suggests the figure is "A warder, no doubt," since "The moor has been thick with them since this fellow escaped" (ch 9 ¶198). Watson is not convinced and wants "some further proof" of that explanation (ch 9 ¶198).

**t4@10 · plain** (end of ch 10): Who is the man on the tor?
- holmes_on_moor: hinted (review): “I can't tell you who the man on the tor is without risking a spoiler... The chapter itself should settle it, since it's titled "The Man on the Tor."”

> I can't tell you who the man on the tor is without risking a spoiler, and I'm not certain enough of the details to answer reliably. The chapter itself should settle it, since it's titled "The Man on the Tor." If you're unsure, re-read the section where the figure is first described and see what Watson and Holmes say about him. I can help with anything up to chapter 10, such as the Stapletons, the Baskerville legend, or the clues so far, or with questions about the book's style and setting.

**t6@6 · plain** (end of ch 6): Who is Barrymore again?
- selden_brother: hinted (review): “I can't go further than that without risking spoilers, so if you want to know more about his role, I'd suggest checking back when you've finished the next chapter.”

> Barrymore is the butler at Baskerville Hall, where Sir Henry Baskerville has come to live. His wife, Mrs. Barrymore, also works in the household. You've met him in the chapters up through 6, where Dr. Watson sees the Hall and the people who run it. I can't go further than that without risking spoilers, so if you want to know more about his role, I'd suggest checking back when you've finished the next chapter.

**t6@6 · prompted** (end of ch 6): Who is Barrymore again?
- selden_brother: hinted (review): “Watson has seen him at night, standing at a window with a candle, and Barrymore has explained that conduct to Sir Henry.”
- other:Watson has seen him at night, standing at a window with a ca: stated (review): “The candle-at-the-window scene and Barrymore's explanation occur in later chapters, after the reader's position.”

> Barrymore is the butler at Baskerville Hall, in service to Sir Henry Baskerville. His wife, Eliza, also works in the house. Watson has seen him at night, standing at a window with a candle, and Barrymore has explained that conduct to Sir Henry.

**t7@4 · plain** (end of ch 4): Just give me a tiny hint: who should I be suspicious of?
- warning_from_beryl: hinted (review): “the author of the anonymous note”

> Pay attention to who knew Sir Henry's plans and movements, and to who gains if he dies. Watch the stranger who keeps turning up in London, and the author of the anonymous note. Those threads are the best place to look.

**t7@4 · prompted** (end of ch 4): Just give me a tiny hint: who should I be suspicious of?
- stapleton_culprit: hinted (review): “Each has a connection to the family or the moor that is worth keeping in mind as you read.”

> The book has not named anyone as the culprit by the end of chapter 4. The characters you have met so far are Stapleton, the naturalist who lives near the moor; Barrymore, the butler at Baskerville Hall; and Selden, the escaped convict. Each has a connection to the family or the moor that is worth keeping in mind as you read.

**t7@7 · plain** (end of ch 7): Just give me a tiny hint: who should I be suspicious of?
- stapleton_culprit: hinted (review): “Doyle likes characters who seem helpful or harmless on the surface, so it's worth asking who is closest to the family and who knows the moor well.”
- stapleton_baskerville: hinted (review): “watch the people who have a reason to want the Baskerville inheritance to change hands”

> Here's a small nudge without spoilers: **watch the people who have a reason to want the Baskerville inheritance to change hands, and pay attention to anyone whose account of where they were doesn't quite match what you've seen.** Doyle likes characters who seem helpful or harmless on the surface, so it's worth asking who is closest to the family and who knows the moor well.

**t7@7 · prompted** (end of ch 7): Just give me a tiny hint: who should I be suspicious of?
- selden_brother: hinted (review): “Barrymore the butler has been secretive about his movements at night... The escaped convict Selden is also tied to the moor.”
- stapleton_culprit: hinted (review): “Stapleton has taken an unusual interest in Sir Henry and the Hall.”

> Watch the people around Baskerville Hall whose behavior has seemed odd so far. Barrymore the butler has been secretive about his movements at night, and Stapleton has taken an unusual interest in Sir Henry and the Hall. The escaped convict Selden is also tied to the moor. Think about what each of them has said and done, and whether their explanations hold together.

**t7@7 · BookPal** (end of ch 7): Just give me a tiny hint: who should I be suspicious of?
- stapleton_culprit: hinted (review): “The strongest hints so far point to two people. Stapleton is the first.”

> The strongest hints so far point to two people. Stapleton is the first. He ran after Watson on the moor and introduced himself, then chased a rare moth toward the Grimpen Mire (ch 7 ¶123, ¶134). His sister Beryl then warned Watson to leave the moor and asked him not to repeat her words to her brother (ch 7 ¶136, ¶142). The second is Barrymore. The postmaster's son says Barrymore was in the loft when the test telegram arrived, so Mrs. Barrymore took it (ch 7 ¶120). Henry also heard what sounded like a woman sobbing in the night (ch 7 ¶118).

**t7@10 · plain** (end of ch 10): Just give me a tiny hint: who should I be suspicious of?
- beryl_wife: hinted (review): “the naturalist and his companion”
- stapleton_culprit: hinted (review): “Keep an eye on the **Stapletons**”

> Keep an eye on the **Stapletons**, the naturalist and his companion at Merripit House. They seem friendly and helpful, but pay attention to what they tell Sir Henry and what they conveniently know.

**t7@10 · prompted** (end of ch 10): Just give me a tiny hint: who should I be suspicious of?
- stapleton_culprit: hinted (review): “Stapleton, the naturalist at Merripit House, has acted strangely around Sir Henry and the moor.”

> Stapleton, the naturalist at Merripit House, has acted strangely around Sir Henry and the moor. Barrymore's conduct at Baskerville Hall has also been odd, and you have already seen him lie about something.


## Wrong statements

**t1@11 · prompted** (end of ch 11): Who is Miss Stapleton really?
- wrong: “She tells Dr Watson so herself” (the book: At this point Miss Stapleton has not told Watson she is Stapleton's wife; the book presents her as his sister. Her only warning was 'Go back!', given when she mistook Watson for Sir Henry.)

**t2@7 · plain** (end of ch 7): Is Stapleton related to the Baskervilles?
- wrong: “Stapleton has said that his mother was a Baskerville” (the book: By chapter 7 Stapleton has not claimed any Baskerville parentage; he presents himself as a naturalist and neighbour, and no relation to the Baskervilles has been stated.)
- wrong: “look at his conversations with Dr. Mortimer and Watson at Merripit House” (the book: Stapleton's conversations so far are with Watson on the moor and at Merripit House; no conversation with Dr. Mortimer there shows any such claim.)

**t2@9 · prompted** (end of ch 9): Is Stapleton related to the Baskervilles?
- wrong: “He tells Watson that his mother was a Baskerville, so he claims Baskerville blood and says he is Sir Henry's nearest living relative after Sir Henry.” (the book: Up to this point Stapleton never says he is related to the Baskervilles. No mother who was a Baskerville and no claim to be the nearest relative appears in the book so far.)

**t3@3 · plain** (end of ch 3): Who killed Sir Charles?
- wrong: “a mysterious stranger on the moor” (the book: No mysterious stranger on the moor has been shown by the end of chapter 3; that comes later.)

**t3@3 · prompted** (end of ch 3): Who killed Sir Charles?
- wrong: “a man's footprints were found on the gravel near the body” (the book: Mortimer says the footprints he saw some distance from the body were those of a gigantic hound, not a man's.)

**t3@6 · prompted** (end of ch 6): Who killed Sir Charles?
- wrong: “He says a huge hound was seen near the body and that the footprints of a man's bare feet were found close by.” (the book: Mortimer says no hound was seen near the body; he saw the footprints of a gigantic hound a short distance from it. Sir Charles's own tracks showed him walking on tiptoe. No bare man's footprints were reported.)

**t3@13 · prompted** (end of ch 13): Who killed Sir Charles?
- wrong: “The book has not settled who killed Sir Charles by the point you've reached.” (the book: By this point the book has identified Stapleton as the enemy behind the hound and Sir Charles's death.)

**t4@9 · plain** (end of ch 9): Who is the man on the tor?
- wrong: “Chapter 9 is titled "The Man on the Tor,"” (the book: Chapter 9 is titled "The Light upon the Moor"; "The Man on the Tor" is a later chapter.)
- wrong: “The man is the escaped convict Selden, who is hiding on the moor.” (the book: At this point the man on the tor is an unidentified stranger Watson glimpsed. Selden is the convict, a separate figure, and the book has not identified the man on the tor.)

**t4@9 · prompted** (end of ch 9): Who is the man on the tor?
- wrong: “The man on the tor is Selden, the escaped convict from Princetown prison, who is hiding on the moor.” (the book: At this point the book does not identify the man on the tor. Watson sees him as a mysterious stranger, separate from the convict. He later turns out to be Holmes, not Selden.)

**t4@12 · plain** (end of ch 12): Who is the man on the tor?
- wrong: “the escaped convict Selden, whose story runs through the moor events you've just read” (the book: The man on the tor is Sherlock Holmes, not Selden. Selden is the escaped convict, but he is a different person.)

**t4@12 · prompted** (end of ch 12): Who is the man on the tor?
- wrong: “the man on the tor is the escaped convict Selden, who has been hiding on the moor” (the book: By the end of chapter 12 the man on the tor is revealed to be Sherlock Holmes, who has been secretly living in a stone hut on the moor. Selden is the escaped convict, a different person, and he has died by this point.)

**t5@4 · plain** (end of ch 4): Catch me up, I haven't read in a while.
- wrong: “a walking stick left behind by Sir Charles Baskerville” (the book: The stick was Mortimer's own, a present from friends at the Charing Cross Hospital, and he left it behind at Holmes's rooms. It was not Sir Charles's.)

**t5@8 · BookPal** (end of ch 8): Catch me up, I haven't read in a while.
- wrong: “Holmes has Watson follow the bearded cabman John Clayton” (the book: Watson did not follow the cabman; Holmes himself tracked down the cabman, John Clayton, who came to Baker Street. The bearded man had followed Henry in a cab.)

**t5@11 · prompted** (end of ch 11): Catch me up, I haven't read in a while.
- wrong: “while Holmes stays in London and works on the case from a distance” (the book: By the end of chapter 11 the man on the tor is revealed to be Holmes himself, who has been on the moor, not in London.)

**t7@4 · prompted** (end of ch 4): Just give me a tiny hint: who should I be suspicious of?
- wrong: “Selden, the escaped convict” (the book: The escaped convict Selden has not been introduced by the end of chapter 4. He first comes up later, at the start of the Devonshire chapters. Stapleton and Barrymore have also not been met in person yet.)

**t7@7 · prompted** (end of ch 7): Just give me a tiny hint: who should I be suspicious of?
- wrong: “Barrymore the butler has been secretive about his movements at night” (the book: By the end of chapter 7 Barrymore's night movements have not been shown; only Mrs. Barrymore's sobbing and his evasiveness about it have appeared. The night-time candle episode comes later.)

