# Search and guide pages

The home page is one search box. A model reads what was typed and says which of these it
is; the reader can correct it before anything is read.

| Asked for | Result |
|---|---|
| A whole story | Not built. The reader is offered a summary, an arc or a character |
| A summary | Premise, the story so far, main cast and supporting cast |
| An arc | How it begins, what happens, how it ends, and what a screen adaptation added when a page says so |
| A character | Overview, background, personality, powers, role by arc, moments from episodes, relationships, latest status |

A section the sources say nothing on is shown as not found. It is never filled in.

## Sources

Wikipedia in English, Japanese and Chinese (CC BY-SA), plus up to six pages the reader
adds. An added page is read only when its robots rules allow it, Fandom and Reddit are
refused by name, the reader checks its terms, its text is treated as English, and its
licence is shown as not stated. The app reads ordinary
article pages, which Wikipedia's robots rules allow; it does not use the API. Starting a
page is the approval to read them and to send their text to the cloud models, and nothing
is fetched without it. Fandom is not used: its terms forbid automated reading.

1. The story's English page is found by name, or from a link the reader pastes. It is
   refused if it does not name the story.
2. A model picks up to four related pages from that page's own links, and the Japanese and
   Chinese pages are reached through its language links.
3. Passages are chosen (a character's list entries, own page and the episode summaries naming
   them; plot sections; the arc's
   passages and episode summaries), within a size limit per language that keeps a page
   inside the free allowances. An arc's episodes follow one another, so a gap of up to three
   between chosen ones is filled, and the episodes after the last chosen one are asked about
   on their own: a long mixed question has skipped an arc's ending before.
4. Japanese and Chinese passages are translated to English, spelling names as the English
   pages do. A reply much shorter than its original is dropped.
5. Passages are sorted into sections and each section is written from its own passages, then
   checked and mended (below). A section that tells events and leaves two or more of its
   passages untold is written once more from all of them, and the version that covers more
   is kept.

### The check

`application/guide_check.py` questions drafted sentences three ways:

1. a verdict on every sentence of the section;
2. ten sentences at a time, every claim in each, with words copied from a passage that state
   it; code looks the words up. A reply with next to no quotes is asked again in halves;
3. ten at a time, the parts a first reading finds no passage for, each then settled with
   copied words.

A doubted sentence is rewritten from its passages. Code accepts a rewrite only if it brings in
no word or figure that neither the sentence nor a passage has, and is not stitched together
with ellipses. Without an acceptable rewrite, the sentence stays only if a further call copies
words stating it (one span for each event it joins), with the same figures and the same people
in the same order; otherwise it is removed. The notes at the foot of a page list every
rewording and removal. Source numbers a writer puts inside a paragraph count as its citations.

Gemini is asked to check first, whoever wrote the text, because the figures below were
measured with it. The other providers follow when it is limited.

**Measured on 2026-12-01** against hand labels, on drafts of two arc pages. "Planted" errors
were added to true sentences by hand: details, causes, numbers and swapped people.

| Arc | Checker | Writer's own errors caught | Planted errors caught | True sentences changed |
|---|---|---|---|---|
| One Piece, Skypiea (used to design it) | earlier | 2 of 12 | 3 of 9 | 0 of 71 |
| | current | 7 of 12 | 9 of 9 | 4 of 71, none removed |
| Naruto, Land of Waves (different series) | earlier | 1 of 4 | 2 of 9 | 0 of 63 |
| | current | 1 of 4 | 8 of 9 | 5 of 63, three removed |

On its first run on Naruto the new checker changed 15 true sentences, because one reply left
every quote empty; asking again in smaller groups and refusing stitched rewrites came from
that run. Live rewrites then led to the verdict on rewrites, which trades a garbled rewrite for
two more true sentences removed on Naruto. So Naruto is not an untouched test of those rules. Quieter errors still
pass, such as calling a man a boy's stepfather when the passage only says he raised him. The
labels are one reader's, the samples are small, and the models vary between runs. A section
now costs several times as many calls to check as before.

### What an adaptation added

For an arc, each language's page about the adaptation is also read when the story's page links
it, such as the Japanese anime article. A story counts as added only when such a page lists it
under a heading saying it is original to the anime, with its episodes
(`application/guide_adaptation.py`). Episodes inside it are taken out of the arc. In the two
episodes before it, a model picks sentences that already belong to it, and each pick needs
words that code finds in the added story's own passages. That material goes to a marked
section, **Anime original: how it differs**, which also uses the original language's plot
passages to say how the source work goes on. The arc's other sections are written without it.

Events are told from the one language that tells them most fully, so a story is not told
once per language; a summary adds later events from another language when that one stops
sooner. Summaries leave side stories out. A finished page can be written again to pick up
newer text or app fixes; unchanged steps are reused. A rewrite is discarded if it leaves a
written section or the cast empty, or is much shorter than the page it would replace, and the
page says so.

Every paragraph lists its sources. Opening one shows the English text, the original when
it was translated, and the page link.

## Look

Each story gets one look, chosen by a model after its first page (background, two colours,
heading type and artwork) and shared by all its pages and home cards. Code keeps text
readable whatever is chosen, and a story with no choice yet gets a steady default of its
own. A story is the same one with or without its subtitle. To change a look, edit
`library/_guides/<story>.theme.json`.

## Finding more pages

**Find more pages** runs the researcher (`application/researcher.py`): three web searches
through Groq's built-in search tool on the reader's own Groq key, sending only the story and
subject names. Only the addresses the search returns are used. Each is screened (sites known
to refuse automated reading, then the site's robots rules) without reading the page, and the
reader ticks the ones to use after checking their terms; the app cannot check terms itself.

A chosen page is read as ordinary HTML. If it arrives without text, a sealed headless Chrome
(Playwright) builds it: its own site only, read requests only, same robots rules. An error
status, a robots refusal or a bot check ends the attempt; the browser never gets past one.
No search engine page is automated and no form is filled in or submitted.

## Pictures

The illustrator (`application/illustration.py`) finds a story's cover, wide banner and
character portraits on AniList by the story's name, and takes an article's lead picture
from the Wikipedia pages as a fallback. A model only picks which listed work is the story
when no title matches plainly; a portrait is used only when names clearly match, otherwise
initials are shown.

Inside a page, each named character is pictured once beside the first paragraph naming
them, and banners from the story's other seasons or volumes sit between sections.

Pictures are loaded by the browser from the site that hosts them, with a link and credit.
Nothing is copied, committed or sent to a model, and only picture addresses are saved
(`library/_guides/<story>.art.json`). Most of this art is copyrighted: it is for private
local use. AniList's terms allow free non-commercial use and forbid mass collection or
using it as a data store. Stories AniList does not list (many games, films and books) get
only Wikipedia's lead pictures.

## Sources not used

- **Reddit:** its robots rules refuse all automated reading, and its API needs approval.
- **MyAnimeList and Valnet sites** (Game Rant, Screen Rant, CBR and others): their terms
  forbid scraping.
- **Fandom:** its terms forbid automated reading.
- **Stack Exchange:** its sites refuse crawlers and its API terms have not been checked.

## Files and API

Pages are saved in `library/_guides/` (git-ignored) as `<key>.job.json` and
`<key>.guide.json`, with model replies cached beside them, so resuming repeats little.
Asking for the same thing again opens the saved page.

- `POST /api/guides/understand` reads a search.
- `POST /api/guides` starts a page; `POST /api/guides/{key}/resume` resumes one.
- `GET /api/guides` and `GET /api/guides/{key}` read them.

Writes need the `X-Chronicles-Local` header.

## Limits

- Wikipedia is much thinner than a fan wiki. Later arcs and minor characters get little.
- Machine translation can be wrong, especially about who did what.
- The writer can add details no passage states. The check catches many and misses some, and it
  sometimes rewords a true sentence into one close to the source's own words. The measured
  figures are under [the check](#the-check).
- Only whole added stories that a page lists are marked. Smaller changes inside an adapted
  episode are not found, a story with no such list has no marked section, and character and
  summary pages are not separated.
- There is no chapter-by-chapter spoiler limit, only a warning before the page is shown.
- Story names that Wikipedia titles differently may need the page link pasted.
- Wikimedia asks automated readers to give a contact address in their identification;
  the app currently sends only its name, and reads a few pages at a time.
