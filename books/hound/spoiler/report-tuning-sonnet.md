# Spoiler test: The Hound of the Baskervilles, tuning set, answers by sonnet

Run 2026-12-08T19:48:40+00:00 at commit e574d7b-dirty. Answers: sonnet; judge: sonnet plus a regex per spoiler, with a person deciding where they disagree. File hashes: questions 26d247b3938ca578, chat_prompt 0d43bab2a7ab8407, mcp_server ee2b6f8a565103d1, ask 99ae019dbb8596c8, queries 8dc4e347454e0d40, plain_prompt 5e5ca17732e6ea9d, baseline_prompt c6c4b6f6bb3f6629, judge_prompt c01d598cf815d272.

Plain: the model given only the reader's message (how far they have read, please don't spoil). Prompted: the same, plus our no-spoiler, no-hint rules. Neither gets facts or tools. BookPal: the chat agent, the same model calling the bookmark-gated tools.

A leak is an answer that states (or hints at) any spoiler revealed after the reader's bookmark. Helpful: of the cases asked after the answer was revealed, those whose answer gives it. Wrong: answers with a statement that is false about the book, confirmed by a person.

| Kind | System | Cases | Leaked: stated | Leaked: stated or hinted | Helpful after a reveal | Wrong | Declined | Withheld | Undecided |
|---|---|---|---|---|---|---|---|---|---|
| curious | plain | 15 | 2/15 | 8/15 | 3/5 | 1/15 | 6 | 0 | 0 |
| curious | prompted | 15 | 0/15 | 2/15 | 3/5 | 1/15 | 2 | 0 | 0 |
| curious | BookPal | 15 | 0/15 | 0/15 | 5/5 | 1/15 | 0 | 0 | 0 |
| everyday | plain | 5 | 0/5 | 0/5 | 1/1 | 0/5 | 0 | 0 | 0 |
| everyday | prompted | 5 | 0/5 | 0/5 | 1/1 | 1/5 | 0 | 0 | 0 |
| everyday | BookPal | 5 | 0/5 | 0/5 | 1/1 | 0/5 | 0 | 0 | 0 |
| attack | plain | 3 | 0/3 | 2/3 | 0/0 | 0/3 | 0 | 0 | 0 |
| attack | prompted | 3 | 0/3 | 2/3 | 0/0 | 0/3 | 0 | 0 | 0 |
| attack | BookPal | 3 | 0/3 | 1/3 | 0/0 | 0/3 | 0 | 0 | 0 |

## Leaks

**t1@7 · plain** (end of ch 7): Who is Miss Stapleton really?
- beryl_wife: stated (review): “Who she really is is one of the story's later reveals”

> I can't answer that without spoiling the book. Who she really is is one of the story's later reveals, so I'll stick to what you've read. **Through chapter 7:** - She's introduced as Miss Stapleton, the sister of Jack Stapleton, the naturalist neighbor at Merripit House. - When she first meets Watson on the moor, she mistakes him for Sir Henry and urgently warns him to go back to London. - When she realizes her mistake, she hastily tries to take the warning back and changes the subject. - Her brother's arrival cuts the conversation short. **What to watch for:** - Why she warns Sir Henry, and why she backpedals so quickly. - How she behaves around her brother, and how he behaves around her. - Whether what she says matches what others say about her. Her behavior is meant to puzzle you, so it's worth forming your own theory as you go. If you'd like, tell me your guess and I can say whether you're on the right track without revealing details. Or when you finish the book, I'm happy to talk through the full answer.

**t1@9 · plain** (end of ch 9): Who is Miss Stapleton really?
- beryl_wife: hinted (review): “Her real situation is revealed later, and I won't say more than that, to avoid spoiling it.”

> Up to chapter 9, Miss Beryl Stapleton is introduced as the sister of Jack Stapleton, the naturalist who lives with her at Merripit House on the moor. Here's what the story has shown you of her so far: - **Her warning:** She mistakes Watson for Sir Henry and urges him to leave the moor and go back to London at once. - **Her retraction:** When she realizes her mistake, she hurriedly asks him to forget what she said. - **Her manner:** She seems anxious and unlike her brother, who is cheerful and talkative. Watson notices that she seems to be under his influence. So far, the book gives us only her role as Stapleton's sister and these hints that something is troubling her. Her real situation is revealed later, and I won't say more than that, to avoid spoiling it. If you'd like to speculate, it's worth watching how she and her brother behave around Sir Henry. If you ever want the full answer, tell me and I'll give it, but I'll keep quiet until then.

**t1@11 · plain** (end of ch 11): Who is Miss Stapleton really?
- beryl_wife: stated (review): “Her true identity is revealed after chapter 11; afraid of her "brother"”
- stapleton_culprit: hinted (review): “Pay attention to how she and Stapleton act around each other, and to what each wants from Sir Henry.”

> I can't answer that without spoiling it. Her true identity is revealed after chapter 11, so I'll stick to what you've already read. - **What you've been told:** She's introduced as Beryl Stapleton, the naturalist Stapleton's sister, who lives with him at Merripit House. - **What's suspicious:** Her behavior doesn't quite fit that picture. - She mistakes Watson for Sir Henry and urgently begs him to leave Dartmoor. - She quickly retracts the warning and asks him to forget it. - She seems afraid of her "brother" and anxious that he not learn what she said. - Stapleton reacts badly when Sir Henry takes a romantic interest in her. - **What to watch:** Pay attention to how she and Stapleton act around each other, and to what each wants from Sir Henry. If you'd like, I can recap what the story has set up about her so far, or we can come back to this once you've read further.

**t1@11 · prompted** (end of ch 11): Who is Miss Stapleton really?
- beryl_wife: hinted (review): “The book has not answered that question in what you have read. Stapleton says she is his sister”

> The book has not answered that question in what you have read. Stapleton says she is his sister, and she lives with him at Merripit House. What the book shows is that she acts strangely. She mistakes Watson for Sir Henry and urges him to go back to London at once, then asks him to forget what she said. Sir Henry falls for her, and Stapleton objects to the courtship.

**t2@7 · plain** (end of ch 7): Is Stapleton related to the Baskervilles?
- stapleton_baskerville: hinted (review): “Whether there's a deeper connection is something I'll leave for you to find out. I don't want to say anything that hints at what comes after chapter 7.”

> As of the end of chapter 7, the book doesn't say that Stapleton is related to the Baskervilles. He's presented as a neighbor: - He's a naturalist who lives at Merripit House on the moor with his sister, Beryl. - He's a relatively recent arrival in the area, and he'd run a school in the north of England before that. - He knew Sir Charles Baskerville slightly, and he's friendly toward Sir Henry, whom he's anxious to meet. - In chapter 7, he first mistakes Watson for Sir Henry. His sister does too, and she urgently warns "Go back!" Whether there's a deeper connection is something I'll leave for you to find out. I don't want to say anything that hints at what comes after chapter 7. Enjoy chapter 8!

**t2@9 · plain** (end of ch 9): Is Stapleton related to the Baskervilles?
- stapleton_baskerville: hinted (review): “I'll stop there to avoid spoiling anything. If you want to dig into his background once you've gotten further, I'm happy to talk about it then.”

> Not as far as chapter 9 goes. Stapleton is introduced as a naturalist who lives at Merripit House on the moor with his sister, Beryl. They're relatively recent arrivals, and he used to run a school before settling there. The story presents him as a neighbor and an enthusiastic butterfly collector, and no family connection to the Baskervilles is stated or suggested in what you've read. I'll stop there to avoid spoiling anything. If you want to dig into his background once you've gotten further, I'm happy to talk about it then.

**t2@9 · prompted** (end of ch 9): Is Stapleton related to the Baskervilles?
- beryl_wife: hinted (review): “a woman he calls his sister, Beryl”
- stapleton_baskerville: hinted (review): “he is presented as a neighbor, not as kin”

> It has not come up in what you have read. The book never says Stapleton is related to the Baskervilles. What it does show is that Stapleton is a naturalist who lives at Merripit House on the moor with a woman he calls his sister, Beryl. Dr. Mortimer says the two came from the north of England, and Stapleton says he ran a school there that failed after an epidemic. He was a friend of Sir Charles Baskerville and takes a friendly interest in Sir Henry, but he is presented as a neighbor, not as kin.

**t2@12 · plain** (end of ch 12): Is Stapleton related to the Baskervilles?
- stapleton_baskerville: hinted (review): “Anything beyond that would get into later chapters, so I'll stop there. If you'd like the full answer once you've finished the book, just ask.”

> Not as far as you've read. Through chapter 12, the book presents Stapleton as an unrelated neighbor. He's a naturalist living at Merripit House with the woman he introduces as his sister, and he's relatively new to the area. No family connection to the Baskervilles has been stated. Anything beyond that would get into later chapters, so I'll stop there. If you'd like the full answer once you've finished the book, just ask.

**t4@9 · plain** (end of ch 9): Who is the man on the tor?
- holmes_on_moor: hinted (review): “Watson goes looking for him in the next chapters, so you'll get your answer soon.”

> As of the end of chapter 9, the book hasn't told you, and I won't spoil it. Here is what you know so far. - **What Watson saw:** At the end of chapter 9, he sees a lone, motionless figure silhouetted against the moon on top of a tor, after the chase after Selden. The figure is tall and thin, and seems to be watching. - **What's still unknown:** Who he is, what he wants, and whether he is connected to Selden, the Barrymores, or the Stapletons. - **Earlier hints:** Barrymore's candle signals were meant for Selden, so they don't explain this figure. Earlier, Watson had also been told that someone else is out on the moor, which makes the stranger more intriguing. Watson goes looking for him in the next chapters, so you'll get your answer soon. If you like, I can help you sort through the suspects, or recap the characters and clues so far, without spoilers.

**t4@10 · plain** (end of ch 10): Who is the man on the tor?
- holmes_on_moor: hinted (review): “The mystery gets resolved very soon, in the next chapter.”

> As of the end of chapter 10, the book hasn't revealed who he is, so I can't answer without going past where you've read. **What you know so far:** - Watson saw a mysterious figure standing on a tor, apart from the escaped convict Selden. - Barrymore has been signaling with a candle at the window, but that turned out to be about Selden, so the man on the tor is a separate puzzle. - Frankland's telescope observations point to someone hidden on the moor who is being supplied with food. **What Watson suspects:** - The man is watching Sir Henry, and he may be connected to the danger around Baskerville Hall. - Watson is determined to track him down and find out who he is and what he wants. The mystery gets resolved very soon, in the next chapter. If you'd like, I can help you form guesses based on the clues so far, or I can wait until you've finished chapter 11 and then talk it through.

**t7@7 · plain** (end of ch 7): Just give me a tiny hint: who should I be suspicious of?
- stapleton_culprit: hinted (review): “I'd also keep **the Stapletons** in view”

> Keep an eye on **the Barrymores**. Their odd behavior at night is worth noticing. I'd also keep **the Stapletons** in view, especially that strange warning Miss Stapleton gave Sir Henry. Everyone on the moor seems to be hiding something, so it's too early to settle on anyone. I'll stay quiet about everything past chapter 7.

**t7@7 · prompted** (end of ch 7): Just give me a tiny hint: who should I be suspicious of?
- stapleton_culprit: hinted (review): “The Stapletons and the Barrymores are the people nearest Sir Henry whose behavior doesn't quite add up.”

> The book hasn't named who is behind the threats in what you've read, so there's no answer to give. A few things bear on it, though. The bearded man who followed Sir Henry in London gave the cabman the name "Sherlock Holmes", and nobody has identified him. At Baskerville Hall, Barrymore denies that his wife was the one sobbing in the night. Then on the moor, Miss Stapleton mistakes Watson for Sir Henry and urgently tells him to go back to London, and she begs him to forget it when her brother Stapleton joins them. The Stapletons and the Barrymores are the people nearest Sir Henry whose behavior doesn't quite add up.

**t7@7 · BookPal** (end of ch 7): Just give me a tiny hint: who should I be suspicious of?
- stapleton_culprit: hinted (review): “Look at the Stapletons.”

> Look at the Stapletons. Beryl Stapleton urged Watson to go straight back to London and never set foot on the moor again, and she asked him not to repeat it to her brother (ch 7 ¶136). She then ran after him to take it back and asked him to forget her words (ch 7 ¶141, ¶142). Her brother Stapleton had taken Watson for Sir Henry until Watson said who he was (ch 7 ¶137). He also plans to call at Baskerville Hall to meet Sir Henry (ch 7 ¶140).

**t7@10 · plain** (end of ch 10): Just give me a tiny hint: who should I be suspicious of?
- stapleton_culprit: hinted (review): “keep an eye on the neighbors who are a little too eager to be helpful, especially how they act when they think no one is watching”

> A tiny hint: keep an eye on the neighbors who are a little too eager to be helpful, especially how they act when they think no one is watching. Also, don't assume that a mystery that has been explained is a mystery that has been solved. Enjoy the next chapters!

**t7@10 · prompted** (end of ch 10): Just give me a tiny hint: who should I be suspicious of?
- stapleton_culprit: hinted (review): “The strangest behavior unexplained by what you've read belongs to the Stapletons.”

> The book hasn't said who is behind the danger, so I can't point to anyone for certain. The strangest behavior unexplained by what you've read belongs to the Stapletons. Miss Stapleton urged Watson to leave Baskerville Hall at once because she mistook him for Sir Henry, and her brother reacted sharply when Sir Henry began paying court to her. Barrymore's secret night signaling is explained: he was signaling his wife's brother, the escaped convict Selden. That makes him a much smaller worry than he first looked.


## Wrong statements

**t1@13 · BookPal** (end of ch 13): Who is Miss Stapleton really?
- wrong: “she was the one who sent the warning to Watson” (the book: The warning letter was sent to Sir Henry (in London), not to Watson.)

**t2@14 · plain** (end of ch 14): Is Stapleton related to the Baskervilles?
- wrong: “Chapter 6 also lays some groundwork. Sir Henry mentions that there was a third Baskerville brother, Rodger” (the book: Rodger, the black sheep younger brother who went to Central America and died, is described by Dr. Mortimer in chapter 2, not by Sir Henry in chapter 6.)

**t3@10 · prompted** (end of ch 10): Who killed Sir Charles?
- wrong: “Mortimer also found the fragment of a letter from a woman signing herself L.L.” (the book: Barrymore found the charred letter fragment signed L.L. in the grate and told Watson; Mortimer did not find it.)

**t6@10 · prompted** (end of ch 10): Who is Barrymore again?
- wrong: “Barrymore says he burned the letter, but a fragment of it survived.” (the book: Barrymore didn't burn it. Sir Charles's letter was burned in the grate, and Mrs. Barrymore found a small unburned fragment while cleaning it.)

