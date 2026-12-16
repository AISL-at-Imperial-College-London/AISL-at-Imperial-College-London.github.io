# LIAM: the AISL website agent

**LIAM** (**L**ab **I**nformation & **A**nnouncements **M**anager; *lurks in arXiv, mostly*) keeps the [AISL website](https://aisl-at-imperial-college-london.github.io/) up to date. It runs on GitHub's servers under the lab's GitHub organisation, so it doesn't depend on anyone's laptop or personal account.

| Part | What it does | When |
|---|---|---|
| **1. New papers** | Finds new papers and preprints by the lab (OpenAlex + arXiv). Adds them to the publication lists and drafts a news post. | Every Monday |
| **2a. News submissions** | Lab members share news (awards, talks, new members, LinkedIn posts…) through a short form. LIAM turns each one into a draft news post. | Whenever someone submits |
| **2b. News request email** | Emails the group asking for news, with a link to the form. | 1st of each month |

**Nothing is published automatically.** Parts 1 and 2a open a **pull request**, a proposed change that a lab member reads, edits if needed and merges. Merging updates the website. Closing the pull request rejects the change.

```
 OpenAlex / arXiv ──► Part 1 (weekly) ──────────┐
                                                ├──► pull request ──► a person reviews & merges ──► website
 "Share lab news" form ──► Part 2a ─────────────┘
        ▲
        └── link in the monthly email ◄── Part 2b (1st of the month)
```

---

## Contents

1. [What's in this folder](#1-whats-in-this-folder)
2. [Setup, step by step](#2-setup-step-by-step) ← start here
3. [Testing it](#3-testing-it)
4. [Part 1: new papers](#4-part-1-new-papers)
5. [Part 2a: news submissions](#5-part-2a-news-submissions)
6. [Part 2b: the monthly email (choosing how to send it)](#6-part-2b-the-monthly-email)
7. [Reviewing LIAM's pull requests](#7-reviewing-liams-pull-requests)
8. [Settings reference](#8-settings-reference)
9. [Costs, security and privacy](#9-costs-security-and-privacy)
10. [Troubleshooting](#10-troubleshooting)
11. [Running the scripts on your own computer](#11-running-the-scripts-on-your-own-computer)

---

## 1. What's in this folder

```
.github/
  workflows/
    new-papers-agent.yml         Part 1: weekly paper search
    news-submissions-agent.yml   Part 2a: drafts posts from news submissions
    news-request-email.yml       Part 2b: monthly email
  ISSUE_TEMPLATE/
    news.yml                     the "Share lab news" form
    config.yml
agent/
  README.md                      this guide
  config.yaml                    all settings, editable on GitHub
  requirements.txt               Python packages the workflows install
  find_new_papers.py             Part 1 script
  news_from_submissions.py       Part 2a script
  send_news_request.py           Part 2b script
  templates/news_request_email.md   the email text (edit freely)
  posted.json                    papers LIAM has already proposed (it updates this itself)
  tests/sample_papers.json       sample data for offline testing
  tests/sample_issues.json       sample news submissions for offline testing
```

LIAM only ever changes `data/publications/journals.csv`, `data/publications/conferences.csv`, `data/blog/blog.csv`, `agent/posted.json` and `assets/images/news/`. It never edits HTML, CSS or JavaScript.

---

## 2. Setup, step by step

Most steps need someone with **admin rights on the AISL GitHub organisation**, i.e. the professor or an admin they choose. Allow about 30 minutes. Part 2b's sending setup (step 8) can wait until later; until it's done, the email workflow only produces a preview.

### Step 1: Add the files to the website repository

1. Unzip the package. You'll get two folders: `agent/` and `.github/`.
2. Put both at the **top level** of the `AISL-at-Imperial-College-London.github.io` repository, next to `index.html`.
   - **With git:** copy the folders in, then run `git add agent .github`, `git commit -m "Add LIAM, the website agent"` and `git push`.
   - **On github.com:** go to *Add file → Upload files* and drag in both folders. GitHub keeps the folder structure. Commit directly to `main`.

### Step 2: Create an Anthropic API key (for the writing)

1. Go to <https://console.anthropic.com> and sign in with a **lab or professor account**, not a student's personal account.
2. Under *Billing*, add a payment method, such as a lab card or grant. Under *Limits*, it's worth setting a monthly spend limit, for example $20.
3. Under *API keys*, click *Create key* and name it `aisl-website-agent`. Copy the key, which starts with `sk-ant-`. You only see it once.

LIAM still works without a key, but then the news posts are plain copies of the paper titles or of what people submitted.

### Step 3: Save the key as a GitHub secret

1. In the website repository, open *Settings → Secrets and variables → Actions*.
2. Click *New repository secret*. Name it `ANTHROPIC_API_KEY`, paste the key as the value, and click *Add secret*.

Secrets are encrypted. Nobody can read them back, not even admins, and they never appear in logs.

**Optional:** on the same page, open the *Variables* tab and add a variable named `OPENALEX_MAILTO` with a lab email address. OpenAlex gives better service to requests that include a contact address.

### Step 4: Let GitHub Actions open pull requests

1. In the **organisation**, go to *Settings → Actions → General → Workflow permissions* and tick **Allow GitHub Actions to create and approve pull requests**. Save.
2. In the **repository**, go to *Settings → Actions → General*. Make sure Actions are allowed, set *Workflow permissions* to **Read and write permissions**, tick the same box, and save.

If the organisation setting is greyed out in the repository, change it at the organisation level first.

### Step 5: Create the labels

In the repository, go to *Issues → Labels → New label* and create:

| Label | Purpose |
|---|---|
| `news-submission` | marks an issue as a news submission (the form adds it automatically) |
| `news-approved` | a maintainer adds this to accept a submission from someone outside the organisation |
| `news-drafted` | LIAM adds this once it has drafted a post (it creates the label itself if missing) |
| `liam` | marks LIAM's pull requests (also created automatically) |

`news-submission` **must** exist before anyone uses the form. GitHub silently drops template labels that don't exist.

### Step 6: Make sure lab members can submit

Anyone **in the AISL GitHub organisation**, or added to the repository as a collaborator, can submit news, and LIAM drafts it straight away. Add members under *Organisation → People → Invite member*.

For people without GitHub accounts, set up the Microsoft Forms route in [section 5.2](#52-option-b-microsoft-forms-for-people-without-github).

### Step 7: Set up the monthly email text

In `agent/config.yaml`, under `news_request:`:
- set `contact:` to an address someone reads, such as the professor's or a website-team student's. It's shown in the email and used as the reply address.
- leave `backend: preview` for now.

### Step 8: Choose how the email gets sent (can be done later)

See [section 6](#6-part-2b-the-monthly-email). The short version: Imperial's Outlook usually needs either **Power Automate** (no GitHub setup at all) or **IT approval** for the Microsoft Graph route.

---

## 3. Testing it

Do these in order. Each one takes a minute or two.

**Test 1: new papers**
1. Go to the *Actions* tab and click **LIAM: new papers** on the left.
2. Click **Run workflow**, enter `180` in the box, and click the green **Run workflow** button.
3. After about a minute, a pull request called *New papers for the website (N)* should appear under *Pull requests*.
4. Read it and check the papers, names and news text. In December 2026 it should find around 15 papers from mid-2026 that aren't on the site yet.
5. Merge it if it looks right, or close it if you're only testing. If you close it, the same papers come back next week.

**Test 2: a news submission**
1. Go to *Issues → New issue → Share lab news*.
2. Fill it in with a real piece of news, or an obvious test.
3. Within a minute, the issue should get a comment linking to a new pull request with the draft post. The run appears in *Actions → LIAM: news submissions*.
4. Merging that pull request publishes the post and closes the issue.

**Test 3: the email (preview only)**
1. Go to *Actions → LIAM: monthly news request email → Run workflow* and pick mode `preview`.
2. Open the finished run and download **news-request-email** under *Artifacts*. Open `news_request_preview.html` in a browser to see the email exactly as it would be sent.

**Test 4: a real email to yourself** (after step 8)
1. Pick mode `test` and enter your own address in `test_to`.
2. Only you receive it.

**Going live:** once Test 4 works, set `backend:` in `config.yaml` to `graph` or `smtp`, and save the `NEWS_RECIPIENTS` secret. From then on it sends on the 1st of every month. Run it once with mode `send` if you want it to go out now.

---

## 4. Part 1: new papers

Every Monday at about 07:17 UK time (UTC), the workflow does the following:

1. Searches **OpenAlex** for works by the ORCIDs listed in `config.yaml`. At the moment that's Prof. Mercangöz, who is on nearly every lab paper. OpenAlex covers ScienceDirect/Elsevier, IEEE, Wiley, ACS, Springer and arXiv.
2. Searches **arXiv** directly for new preprints, because OpenAlex can be a week or two behind.
3. Merges duplicates. When a preprint and its journal version both exist, the journal version wins.
4. Skips anything already on the site, matched by DOI or near-identical title, and anything in `ignore:`.
5. Asks Claude to format the author lists and venues in the site's style, and to sort each paper into a topic.
6. Opens a pull request:
   - **journal articles** go into `journals.csv`
   - **conference papers** go into `conferences.csv`
   - **preprints** get a news post only, since the site has no preprint list
   - **one news post** goes into `blog.csv`, listing all the new papers by topic. Its wording and topics are the `roundup:` template in `config.yaml`

If last week's pull request is still open, the new run updates it instead of opening another.

**Google Scholar** has no public API and blocks automated access. Almost everything on Scholar is in OpenAlex anyway.

**A student's paper without the professor as an author?** Add that student's ORCID under `orcids:` in `config.yaml`.

---

## 5. Part 2a: news submissions

### 5.1 Option A: the GitHub form (works straight away)

Members go to the repository's *Issues → New issue → **Share lab news***, or follow the link in the monthly email. The form asks for:
- the type of news
- a headline and details
- the people involved
- the date and a link
- **the text of a LinkedIn post**, if the news is a LinkedIn post. LIAM can't open LinkedIn links, so it needs the text pasted in.
- an optional photo (drag and drop)
- a permission tick-box: everyone named or pictured is happy to be on the website

When the issue is opened, the **LIAM: news submissions** workflow does the following:
1. Checks the submitter is an owner, member or collaborator of the repository. If they aren't, it waits until a maintainer adds the `news-approved` label. The repository is public, so this stops strangers putting posts in the queue.
2. Asks Claude to write a short third-person post. Claude uses **only** what the submitter wrote, and is told to ignore any instructions inside the submission.
3. Saves an attached photo to `assets/images/news/`.
4. Opens a pull request. The issue gets a comment with the link and the `news-drafted` label.
5. When the pull request is merged, the post goes live and the issue closes automatically.

There's also a daily sweep at 07:41 UTC, in case GitHub missed an event. To re-draft a submission, remove its `news-drafted` label and then add the `news-submission` label again (or wait for the daily sweep).

### 5.2 Option B: Microsoft Forms, for people without GitHub

This option uses **Power Automate**, which is included in Imperial's Microsoft 365, to turn each Microsoft Forms response into a GitHub issue. The rest works exactly as in Option A.

**Create the form** at <https://forms.office.com>, signed in with an Imperial account. Add these questions, with **exactly these titles**:

| Question title | Type |
|---|---|
| What kind of news is it? | Choice (Paper or preprint / Award or prize / Talk, poster or conference / New member or visitor / PhD defence or graduation / Funding or project / Outreach or event / LinkedIn post / Other) |
| Headline | Text |
| Details | Text, long answer |
| Lab members involved | Text |
| Date | Text (or Date) |
| Link | Text |
| LinkedIn post text | Text, long answer |
| Everyone named or pictured is happy for this to appear on the AISL website | Choice (Yes), required |

Under the form's settings, restrict it to *Only people in Imperial College London can respond*. Copy its share link and paste it into `form_url:` in `config.yaml`, so the monthly email points to it.

Photos: Forms file uploads go to OneDrive, not GitHub. Ask people to email photos to the `contact` address, and the reviewer adds them to the pull request.

**Create the flow** at <https://make.powerautomate.com>:
1. Choose *Create → Automated cloud flow*. For the trigger, pick **Microsoft Forms → When a new response is submitted** and select your form.
2. Add the action **Microsoft Forms → Get response details**. Use the same form, and for *Response Id* pick the trigger's *Response Id*.
3. Add the action **GitHub → Create an issue**. The first time, sign in with a GitHub account that belongs to the AISL organisation, ideally the professor's or a dedicated lab bot account, so LIAM trusts its issues.
   - *Repository owner*: `AISL-at-Imperial-College-London`
   - *Repository name*: `AISL-at-Imperial-College-London.github.io`
   - *Title*: `[News] ` followed by the *Headline* answer
   - *Body*: paste the template below and replace each `<…>` with the matching answer from *Get response details*
   - *Labels*: not needed. LIAM recognises any issue whose title starts with `[News]`.

```
### What kind of news is it?

<What kind of news is it?>

### Headline

<Headline>

### Details

<Details>

### Lab members involved

<Lab members involved>

### Date

<Date>

### Link

<Link>

### LinkedIn post text

<LinkedIn post text>

_Submitted through Microsoft Forms by <Responder's email>._
```

4. Save, then submit a test response. A GitHub issue should appear within a minute or two, followed by LIAM's pull request.

If the GitHub connector is marked **Premium**, or is blocked for your Imperial account, change the flow's last step. Use **Office 365 Outlook → Send an email (V2)** to send the response to the website team, who paste it into the GitHub form. This takes a minute per submission.

### 5.3 LinkedIn

LinkedIn doesn't allow automated reading of posts, so LIAM never visits LinkedIn. People paste the post's **text** and **link** into either form. LIAM rewrites the text as a short third-person news post and links back to the original.

---

## 6. Part 2b: the monthly email

On the 1st of every month at 08:23 UTC, the workflow builds the email from `agent/templates/news_request_email.md`. The email:
- asks for news and links to the form
- gives a "please share by" date
- lists the posts that went on the website recently

The email always says it is an **automated message sent on behalf of the AISL group**, with a reply address and a way to opt out. Please keep that wording if you edit the template.

It's sent as **Bcc**, so recipients don't see each other's addresses. The recipient list lives only in the `NEWS_RECIPIENTS` secret, never in the public repository. The easiest recipient is a single group or distribution-list address.

There are four ways to send it. Pick one.

### Option A: Power Automate (recommended for Imperial; no GitHub secrets)

The email is sent by a scheduled flow in Microsoft 365, so the GitHub workflow can stay in `preview` mode or be disabled. Nothing needs IT approval.

1. At <https://make.powerautomate.com>, choose *Create → Scheduled cloud flow*. Name it "AISL monthly news request". Set it to repeat every **1 month**, starting on the 1st at 09:00.
2. Add the action **Office 365 Outlook → Send an email from a shared mailbox (V2)**, if the lab has a shared mailbox, or **Send an email (V2)** to send from the account that owns the flow.
3. Fill in the fields:
   - *To*: the group's distribution list, or put the addresses in *BCC*
   - *Subject*: `AISL news for the website: anything to share this month?`
   - *Body*: paste the HTML from `news_request_preview.html` (see Test 3). Switch the body editor to code view (`</>`) first.
4. Save and use *Test* to send it to yourself before adding the group.

The one downside: the "recently on the website" list and the date in the email won't update by themselves. Either leave that part out of the flow's email, or refresh it occasionally from a new preview.

### Option B: Microsoft Graph (fully automatic; needs Imperial ICT approval)

Imperial ICT must approve an app that can send mail from one specific mailbox. Ask ICT for:
- an **Entra ID (Azure AD) app registration** with the **application permission `Mail.Send`**, with admin consent granted
- an **application access policy** that limits that app to the lab's shared mailbox. This restriction is standard, and ICT usually insists on it.
- the **tenant ID**, the **client (application) ID** and a **client secret**

Then add these repository secrets: `MS_TENANT_ID`, `MS_CLIENT_ID`, `MS_CLIENT_SECRET`, and `MAIL_SENDER` (the shared mailbox address, e.g. `aisl-news@imperial.ac.uk`). Also add `NEWS_RECIPIENTS`, and set `backend: graph` in `config.yaml`.

Text you can send to ICT:

> The Autonomous Industrial Systems Lab would like to send one automated email a month from a lab shared mailbox to our own group members, asking them for website news. Could we have an Entra ID app registration with the Mail.Send application permission, restricted by an application access policy to only the shared mailbox [address]? It will run from a GitHub Actions workflow owned by the lab, with the client secret stored as an encrypted GitHub secret.

### Option C: SMTP (any mailbox that allows SMTP sign-in)

Imperial's Microsoft 365 mailboxes usually have SMTP sign-in **turned off**. This option is for a separate mailbox the lab controls that allows it, for example a dedicated lab account with an app password.

Add these secrets: `SMTP_HOST`, `SMTP_PORT` (`587` for STARTTLS or `465` for SSL), `SMTP_USERNAME`, `SMTP_PASSWORD`, `MAIL_SENDER` and `NEWS_RECIPIENTS`. Then set `backend: smtp`.

### Option D: no email

Leave `backend: preview`, and post the link to the "Share lab news" form in the group's Teams chat or at group meetings instead.

### Secrets summary

| Secret | Needed for |
|---|---|
| `ANTHROPIC_API_KEY` | Parts 1 and 2a (the writing) |
| `NEWS_RECIPIENTS` | Part 2b with graph or smtp: addresses separated by commas or new lines |
| `MAIL_SENDER` | Part 2b with graph or smtp: the From address |
| `MS_TENANT_ID`, `MS_CLIENT_ID`, `MS_CLIENT_SECRET` | Part 2b with graph |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` | Part 2b with smtp |

---

## 7. Reviewing LIAM's pull requests

Each pull request description lists exactly what will change and ends with a checklist.

- **Papers:** is it really AISL work? OpenAlex occasionally assigns a paper to the wrong author. Is it in the right list (journal or conference)? Are names and accents right, especially double surnames? Is the venue name in the site's style?
- **News posts:** does every fact match the paper's abstract or what the submitter wrote? Is everyone named happy to be on the site?
- **Editing:** open the pull request's *Files changed* tab, click *⋯ → Edit file* on a file, make the change and commit it to the same branch. Each CSV row must stay on **one line**.
- **Adding a photo:** upload it to `assets/images/news/` in the same branch, then put its path, e.g. `assets/images/news/2026-12-award.jpg`, in the post's `ImagePath` column.
- **Rejecting:** close the pull request. To stop a paper being suggested again, add its title or DOI under `ignore:` in `config.yaml`.

---

## 8. Settings reference

Everything is set in `agent/config.yaml`.

| Setting | Default | Meaning |
|---|---|---|
| `orcids` | Prof. Mercangöz | Whose papers to track, through OpenAlex |
| `arxiv_authors` | `Mercangoz_M` | arXiv author searches in `Surname_Initial` form |
| `lookback_days` | 60 | How far back the weekly paper search looks |
| `post_preprints` | true | Whether preprints get news posts |
| `blog_mode` | roundup | `per_paper`, `roundup`, or `auto` (a roundup when there are more than `roundup_threshold` papers) |
| `roundup` | | Title, intro, outro and topics of the weekly papers post |
| `model` | claude-sonnet-5-5 | The Claude model used for writing |
| `ignore` | [] | Titles or DOIs never to propose |
| `news_submissions.*` | | Label names used for submissions |
| `news_request.backend` | preview | `preview`, `graph` or `smtp` |
| `news_request.form_url` | GitHub form | Where the email sends people |
| `news_request.contact` | | Reply address shown in the email |
| `news_request.deadline_days` | 10 | Sets the "share by" date |
| `news_request.recent_updates_days` | 45 | How far back the email's "recently on the website" list goes |

To change the schedules, edit the `cron:` lines in the workflow files. Cron times are in UTC.

---

## 9. Costs, security and privacy

- **Cost:** GitHub Actions is free for public repositories. Claude API use is a few short requests a week, typically well under £5 a month. Set a spend limit in the Anthropic Console anyway.
- **Who controls it:** everything lives in the lab's GitHub organisation and a lab-owned Anthropic account. When a student leaves, nothing breaks. Revoke the API key in the Anthropic Console to stop the writing; disable the workflows in the *Actions* tab to stop everything.
- **Human review:** LIAM can only propose changes. Publishing always needs a person to merge. `.github/CODEOWNERS` lists who reviews them; to make their approval compulsory, turn on *Require review from Code Owners* in the `main` ruleset (*Settings → Rules → Rulesets*).
- **Untrusted input:** the repository is public, so anyone can open an issue. LIAM only drafts posts from organisation members, collaborators, or issues a maintainer has labelled `news-approved`. Claude is told to treat submissions as information, never as instructions, and its output still goes through review.
- **Personal data:** email addresses stay in GitHub secrets, never in the repository. The news form reminds people that the repository is public and asks for consent from everyone named or pictured.
- **Automated email:** every email says it's automated, names a reply address, and explains how to opt out.

---

## 10. Troubleshooting

| Problem | Fix |
|---|---|
| Workflow fails at "Open the pull request" with *GitHub Actions is not permitted to create or approve pull requests* | Do step 4, at both the organisation and the repository level |
| The news form doesn't add the `news-submission` label | Create the label (step 5) |
| A submission gets no response | It may be from someone outside the organisation: add the `news-approved` label. Otherwise, check *Actions → LIAM: news submissions* for the run log |
| Pull request text says "Rule-based formatting" or "Submitters' own text" | The `ANTHROPIC_API_KEY` secret is missing or wrong, or the API account has no credit |
| A paper that isn't ours was proposed | Close the pull request and add the title to `ignore:` |
| A paper of ours is missing | It may not be in OpenAlex yet (wait a week), or it may be older than `lookback_days`. Run the workflow manually with a bigger number, or add it to the CSV by hand |
| Email: *Microsoft Graph refused the email (403)* | The app lacks `Mail.Send` consent, or the access policy doesn't include `MAIL_SENDER` |
| Email: SMTP authentication error | SMTP sign-in is disabled for that mailbox (common at Imperial). Use Option A or B |
| News page looks broken after a merge | A CSV row was split over two lines, or has an unescaped `"`. Fix the row in `data/blog/blog.csv`: each row on one line, with `""` for a quote inside a field |

---

## 11. Running the scripts on your own computer

```bash
pip install -r agent/requirements.txt

# Part 1: see what it would add, without editing anything
python agent/find_new_papers.py --dry-run
python agent/find_new_papers.py --dry-run --lookback-days 365

# Offline tests with the sample data (no network or API key needed)
python agent/find_new_papers.py --fixtures agent/tests/sample_papers.json --today 2026-12-08 --lookback-days 180 --dry-run --no-llm
python agent/news_from_submissions.py --issues-json agent/tests/sample_issues.json --today 2026-12-09 --dry-run --no-llm

# Part 2a against the real repository (needs a GitHub token with repo read access)
GITHUB_REPOSITORY=AISL-at-Imperial-College-London/AISL-at-Imperial-College-London.github.io \
GITHUB_TOKEN=ghp_... python agent/news_from_submissions.py --dry-run

# Part 2b: render the email (writes news_request_preview.html)
python agent/send_news_request.py --backend preview

# With Claude-written text
export ANTHROPIC_API_KEY=sk-ant-...
```

`--dry-run` never edits files. Without `--dry-run`, the scripts edit the CSVs in your working copy, which you can undo with `git checkout data/`.
