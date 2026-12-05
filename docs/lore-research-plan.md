# Plan: recall, then check (lore research)

Status: **approved on 2026-12-02, with grey sites held for approval. Step 2 is built as a command
and failed its pass mark on 2026-12-04; step 3 has not started.**
On 2026-12-04 you allowed Project Amber passages to go to Gemini inside the app.

## Goal

You ask a lore question, such as "what caused the Cataclysm?" or "what was the Swarm Disaster?".
An agent researches it without help during the run and writes a page that says what the game's
texts support, what they contradict, what is only interpretation and what is still unanswered.

Genshin Impact and Honkai: Star Rail are the first tests. Nothing in the code is specific to
either, or to any website.

## What the first test showed

Groq and Gemini each answered the Cataclysm question from memory. Claude then checked the claims
by hand against English game text on one database site.

| | Gemini | Groq |
|---|---|---|
| Claims | 11 | 12 |
| Confirmed | 3 | 2 |
| Partly right or partly wrong | 4 | 1 |
| Contradicted | 0 | 1 (its main story) |
| Source named did not support it | 1 | none checked |
| Not checked | 3 | 8 |

- A model's memory is a useful list of leads, not a source.
- The sources it names are unreliable. Some facts were in a different quest.
- Both models were behind the game's current content.
- This was one question, one run, and key lines were searched rather than whole texts read.

### Step 0: the Swarm Disaster (2026-12-02)

The same test on Star Rail, using released texts on its Project Amber site.

| | Gemini | Groq |
|---|---|---|
| Claims | 11 | 12 |
| Confirmed | 2 | 0 |
| Partly right or partly wrong | 5 | 0 |
| Contradicted | 0 | 3 |
| Not found | 4 | 9 |

The source settled 7 of Gemini's 11 claims, so it passes on a usable set of leads. It settled
10 of all 23, because most of Groq's claims described things no text mentioned. Use Gemini, not
Groq, for recall. The site lists no quests, so the game mode named after the disaster was not
read.

### Step 1: finding the texts (2026-12-02)

A script got Gemini's Cataclysm claims without the sources it had named. From 1,071 titles on the
site it chose 24 pages, read them, and kept only quotes that code found on the page. Claude then
judged each quote. The hand check had settled seven claims; the table above said six in error.

| Result | |
|---|---|
| Settled claims it found the right text for | 5 of 7 (passes) |
| Missed | Makoto, although the page with the answer was read; Dragonspine, whose weapon story was not chosen |
| Verified quotes that really bear on their claim | 8 of 16 |
| Pages that contributed a useful quote | 3 of 24 |

- Choosing pages by title works well enough.
- **A quote that exists is not evidence.** Half the quotes were real lines about something else,
  some marked as contradicting a claim. A claim needs a second question: does this quote say it?
- Asking about all claims at once over a long text missed answers, including most of Caribert.
  Ask about few claims over shorter parts.

### Step 1 rerun, same pages (2026-12-02)

Texts were read in parts of 18,000 characters, each page was asked only about the claims it had
been chosen for, and a second question judged whether each quote bears on its claim.

| | First run | Rerun |
|---|---|---|
| Quotes kept that bear on their claim (Claude's judgement) | 8 of 16 | 12 of 14 |
| Settled claims with the right text | 5 of 7 | 5 of 7 |
| Model calls | about 35 | 81 |

- Both of the earlier misses in pages already read were found: Makoto, and the curses in Caribert.
- One claim was lost, the Seven being summoned, because its page had not been chosen for it. **Ask
  every part about every claim**; the two runs together found 6 of 7.
- The judging question helps but is lenient about strength: it often answered "says" for a quote
  that states only part of a claim. "Confirmed" needs every part of the claim covered.
- The changes were made knowing where the first run failed, on the same pages. This is not a
  clean test. At 81 calls a question, 500 free calls a day allow about six questions.

### Step 2: the first agent (2026-12-04)

`python -m src.lore_research genshin "<question>"`, run from `services/intelligence`. The approved
sites are listed in the git-ignored `library/_lore/<world>/sites.json`; only those approved for
Gemini are read. Notes are saved beside it. It does not yet search the web for new sites.

One run on the Cataclysm, unaided. Claude compared it with the hand check.

| | |
|---|---|
| Claims recalled | 6, mostly compound (the earlier test recalled 11) |
| Texts read | 22 in three rounds; 6 supplied evidence |
| Hand-check results reached | 4 of 7: the date, no god, Makoto's death, the curses |
| Missed | The Seven being summoned and Rukkhadevata (their quest was never chosen); Dragonspine |
| Also found | Alberich founding the Abyss Order, the two curses by ancestry |
| Quotes shown that are not in the text | 0 (code checks) |
| "Confirmed" labels that overstate their quote | At least 2 of 10 |
| Disagreements found by the challenge visit | 0 |
| Model calls | 92 |

**Failed**, for these reasons:

- A claim is only as strict as its parts. "The Seven, Gold, the sibling and Dainslief were
  involved" was one part, and a quote about Dainslief alone confirmed it. Claims found in the
  texts are never split at all.
- Recall gave few leads: nothing about Rukkhadevata or Dragonspine, so nothing aimed the reading
  at them.
- Claims raised from the texts were often true but beside the question (hilichurl masks, a
  mechanised god).
- The three-round limit stopped it with parts still open.

#### Second run, after three fixes (2026-12-04): worse

Changed: recall from four sides and then merged; every claim split into single facts; a stricter
test for what a text adds. Same question and approved site.

| | First run | Second run |
|---|---|---|
| Claims recalled | 6 | 5 (each side gave only 1 or 2) |
| Texts read | 22 | 20 |
| Hand-check results reached | 4 of 7 | 1 of 7 (Makoto) |
| "Confirmed" that overstate their quote | at least 2 of 10 | 1 of 2 |
| Model calls | 92 | 80 |

- Asking from four sides did not bring more leads.
- The main quest holding most answers, We Will Be Reunited, was not chosen in any round.
- The splitter still left some compound claims whole.
- Recall and the choice of texts swing widely between runs: the same Gemini model gave 11, 6 and
  5 claims. With one run each, the fixes cannot be told apart from that swing.

Tuning prompts has not made it reliable. The next thing to test is whether a stronger model
recalls and chooses better, using only titles, before any more reading.

#### Is a stronger model better? (2026-12-04): yes

Three runs each on the Cataclysm. Recall got the question alone; choosing got the question and the
1,071 titles, and picked 12. No page was read. "Topics" are the seven the hand check settled,
matched by keyword; "key texts" are the five it used.

| Model | Claims | Topics recalled (of 7) | Key texts chosen (of 5) |
|---|---|---|---|
| gemini-3.5-flash-lite (used so far) | 10, 10, 9 | 4, 5, 4 | 1, 2, 1 |
| gemini-3.5-flash | 16, 16, 16 | 6, 5, 7 | 3, 4, 3 |
| Groq gpt-oss-120b (recall only) | 12, 10, 12 | 0, 1, 2 | not tried |

- gemini-3.5-flash is clearly better at both, and steadier. It chose We Will Be Reunited, Caribert
  and Transient Dreams every time, Akasha Pulses once, and the Dragonspine weapon never.
- Its Dragonspine claims are about the dragon Durin, not the nail the weapon story describes.
- Asked directly, the small model recalled 9 or 10 claims; inside the agent it gave 6, then 5.
  The agent's recall prompts, the four sides most of all, cost leads.
- gemini-3.8-flash returned errors. gemini-3.7-flash gave no reply before the time limit.
- The free daily limit of gemini-3.5-flash has not been checked.

#### Third run, stronger model deciding (2026-12-04)

gemini-3.5-flash recalls (one direct question again) and chooses texts; the small model still
reads and judges.

| | First run | Second run | Third run |
|---|---|---|---|
| Claims recalled | 6 | 5 | 14 |
| Texts read / supplying evidence | 22 / 6 | 20 / 4 | 30 / 12 |
| Hand-check results reached (of 7) | 4 | 1 | 4 |
| Claims confirmed / partly / unchecked | 10 / 3 / 1 | 2 / 1 / 4 | 6 / 8 / 5 |
| Model calls | 92 | 80 | 139 |

- Reached: the date, Makoto, Rukkhadevata and the curses. Missed: Khaenri'ah having no god, the
  Seven being summoned (neither was recalled, so neither was recorded although the quests were
  read) and Dragonspine's nail (its weapon story was never chosen).
- Much more material, including the Five Sinners, Durin and Kitsune Saiguu.
- Of six "Confirmed", one overstates: its quote is about an older disaster. Three of the six are
  vague lines from texts that do not help answer the question.
- The judge is now strict the other way: "partly" for facts a reader would accept, such as a
  place being in a country.
- It stopped at the 30-page limit and twice waited on a rate limit.

**Still failed.** About 140 calls a question allows about three a day.

### The library and the data feed (2026-12-05)

Approved: save all of the site's released texts on this PC and search them. The sections below
that describe choosing texts by title are history.

- `python -m src.lore_research <world>` saves the library; adding a question researches it.
- 7,419 texts are listed. Opening each page took about 8 seconds, so the pages' own data feed is
  used instead: the site's robots file allows everything and no terms were seen.
- Only texts the web lists show with "Unreleased Content" off are asked for. The feed's lists hold
  a few more (3 quests, 26 weapons), which are never requested.
- On four texts compared, the feed matched the pages and added text the pages kept hidden, such as
  the second volume of a book.
- One request at a time with half a second between them (one second until 2026-12-05). A refusal, or a reply that is not data, ends the saving.

### First run of the search agent (2026-12-05)

992 texts saved (quests so far archon only, books, artifacts, weapons), 80 searches, 300
passages, 25 notes, 50 model calls. **Not good enough.**

- Hand-check results reached: 2 of 7 clearly (the date, the curses). Missed: no god, the Seven
  summoned, Makoto, Rukkhadevata's sacrifice and the nail. The title-picking agent reached 4.
- Never found: the king's research into the Abyss, which is the cause.
- New and useful: the Five Sinners' temptation, Ronova's curse, the Third Descender guess, and
  lines from Natlan, Nod-Krai and Snezhnaya.
- The account is a list of findings more than a story, with some beside the point.
- A bug dropped the last ten passages of every round and never returned to them, so the Makoto
  passage, ranked first for its search, was not read. Fixed afterwards; not rerun.
- Passages with the Seven summoned and Khaenri'ah having no god were read and no note was kept:
  the small model under-reads ten passages at a time.

### Search agent on the full library (2026-12-05)

Four passages per reading call (was ten), every search hit read, all 7,418 texts. 56 searches,
275 passages, 57 notes, 83 model calls; it stopped itself, judging the question answered.

- Much better account: the king's obsession with the Abyss, the Five Sinners, Gold, the curses,
  and events in Natlan, Sumeru and Nod-Krai, each with quoted lines.
- **Still fails.** It never says who destroyed Khaenri'ah (the gods), nor that the Seven were
  summoned, that it had no god, or the nail. Makoto's death and Rukkhadevata's sacrifice appear
  only as going there and disappearing.
- All but the nail were in passages it read and kept no note from: **the reading model skips
  lines.** Searching is no longer the main limit. The nail's text shares no word with a search.
- Some sentences are wrong or muddled (a disagreement that is not one, a time order no quote
  gives), and only one sentence was dropped: the final check is lenient.

#### Why lines were skipped (2026-12-05)

Both models got five passages the run had read without a note, with three others each.

| Reader | Key line kept (of 5), after the fix below |
|---|---|
| gemini-3.5-flash-lite, no notes shown | 2 |
| gemini-3.5-flash-lite, with the run's notes | 1 |
| gemini-3.5-flash, with the run's notes | 3 |

- **Part of the fault was ours.** Saved dialogue starts every line with the speaker's name, and a
  quote running over two lines of one speaker failed the word check and was silently dropped. The
  line saying the Seven were summoned was lost this way. Fixed: of 191 saved quotes, 182 are now
  accepted (169 before).
- The stronger model is only somewhat better as a reader. Neither noted that Khaenri'ah had no
  god, or Rukkhadevata's sacrifice.
- Five passages, one run each: a small test. The full run has not been repeated with the fix.

## How a run works

1. **Recall.** The model lists what it believes, claim by claim, and the question's open parts.
   These are leads and are never shown as fact.
2. **Survey.** The agent searches for sources and for every name in the claims, in other
   spellings too.
3. **Check.** For each claim it reads the relevant texts and records what they say. It looks for
   the claim itself, not only the source the model named.
4. **Dig.** It follows new names found in the texts, and records what no model mentioned.
5. **Challenge.** It goes back to the texts behind each conclusion and looks for texts that
   disagree.
6. **Write.** One pass, from the notes only.

It stops when nothing is open, or when a limit is reached and the open parts are listed.

### What the agent decides, and what code decides

| The agent | Code |
|---|---|
| What to search, which result to read, which name to follow, when it is done | Which sites may be read, request pace, limits, and whether a quote is really in a page |

The agent works with four actions: **search**, **read**, **note** and **finish**. There is no
agent framework.

### Labels

| Label | Meaning |
|---|---|
| Confirmed | A text says it. Code has found the quoted words in the saved page |
| Partly | A text supports some of it and not the rest, which is shown |
| Contradicted | A text says otherwise |
| Unchecked | From memory only, or no text was found. Never presented as fact |
| Theory | Interpretation or "what if", kept on its own page |

Each note keeps who is speaking, since characters and in-world books can be wrong, and the date
the page was read.

## Sources

No site is written into the app. The agent finds sites by search and screens each one before
reading it. Verdicts are remembered with their reason.

| The site | Action |
|---|---|
| Refuses by robots rules, a block, a bot check or its terms | Never read |
| Needs a login | Never read |
| Leaked, beta or unreleased content | Never read. A site that offers it behind a setting may be read with the setting off |
| Open licence, robots rules allow, no ban found | Read, and record why |
| Robots rules allow, but no terms or licence ("grey") | Held for your one-time approval (recommended) |

Project Amber is grey. You approved it for the test on 2026-12-02. No terms were seen on the
pages opened. Game text belongs to HoYoverse: keep it local and never commit or share it. Read
only what a question needs, slowly, and stop if the site blocks or objects.

## The page you get

A short answer, a timeline where texts support an order, the claims with their labels and
evidence, what the models believed that did not hold up, and the open questions.

## Keep it small

- One loop and one notes file per question, saved after every step so a run can resume.
- Reused: the model calls with saved replies, web search, site screening, the page reader and the
  "quoted words must exist" check.
- Not reused: the earlier research engine, and the multi-step sentence checker.
- Starting limits, to be tuned: 20 searches, 40 pages, three visits per conclusion.

## Risks

1. **Finding the right text is the hard part, and is untested.** The database has lists of quests,
   books and weapons but the test found no full-text search. The agent must choose by title,
   follow names, and index what it has already read. It does not copy a whole site.
2. **Pages are built in the browser, with sections behind tabs.** The reader must load each
   section. Whether each has its own address needs checking.
3. **Weak reasoning.** Free models may miss subtle links between texts.
4. **Free limits.** A large question may take several days. Cost is not measured.
5. **Cloud use.** Picked passages go to Groq and Gemini. Gemini's free tier may use them to
   improve Google's products.
6. **A source may disappear** or change its terms.

## Order of work

Each step has a pass mark. A failed step is reconsidered before the next one starts.

| Step | Work | Pass mark |
|---|---|---|
| 0 | Repeat the recall and hand check for the Swarm Disaster, without app code | A readable source exists for Star Rail and settles at least half the claims |
| 1 | Finding test: give a script only the claims and let it locate the texts | It finds the texts for at least 4 of the 6 claims the hand check settled |
| 2 | Smallest agent: recall, check, dig, challenge, saved notes | On the Cataclysm it reaches the hand check's results unaided, and no "Confirmed" lacks a real quote |
| 3 | The lore page in the app | You can follow every claim to its text |
| 4 | Phanes, the Aeon War, Rubert's research, "what if" pages | Your judgement against your own knowledge |

You know the lore: before step 2, list about five texts any good answer must find. The agent does
not see the list.

## Still to decide

1. Decided: grey sites are held for approval. Star Rail's Project Amber is read for released
   texts only, with its unreleased-content setting off.
2. Decided on 2026-12-04: Project Amber passages may go to Gemini in the app. Not to Groq.
3. Is the Cataclysm still the first question, or is there one you care about more?

Approving this plan also means updating the rule in `AGENTS.md` that the app reads only sites you
approved, to match your answer to the first question.
