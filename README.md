# Prasoon's Personal Website & Blog

Repository powering [prasoon1207.github.io](https://prasoon1207.github.io/).

---

## 📁 Directory Structure

```text
blog/
├── content/                # ✍️ Write your markdown posts here (*.md)
│   └── template.md.draft   # Example post template
├── post/                   # 📄 Compiled HTML posts (generated automatically)
├── templates/              # 🎨 HTML templates
│   ├── index_template.html
│   └── post_template.html
├── hat_xlt/                # 📊 Project page assets & interactive figures
├── images/                 # 🖼️ Profile pictures, media, and static assets
├── scripts/                # ⚙️ Build modules & utility scripts
│   ├── sitegen/            # Modular Python 3 static site generator
│   ├── preview_server.py   # Localhost-only auto-rebuilding dev server
│   └── update_fpl.py       # FPL mood score updater
├── tests/                  # 🧪 Automated Python unittest suite
├── build.py                # Python CLI entrypoint for building the site
├── build.sh                # ⚡ Build wrapper (runs build.py)
├── preview.sh              # 🌐 Preview locally at http://127.0.0.1:8000
├── new-post.sh             # 📝 Helper to scaffold a new markdown post
├── publish.sh              # 🚀 Safely build, review, commit, and push
├── index.html              # Main site homepage (generated from template)
├── style.css               # Site styles
├── fpl-init.js             # Pre-paint cached FPL tint initializer
├── fpl-mood.js             # Dynamic FPL background tint loader
├── mathjax-config.js       # MathJax configuration for blog posts
└── fpl.json                # Latest Fantasy Premier League mood score
```

---

## 🚀 Quick Start: Everyday Workflow

### 1. Create a New Post
Run:
```bash
./new-post.sh "Your Post Title"
```
This automatically creates a dated markdown file in `content/`, e.g.:
`content/2026-09-03-your-post-title.md`

### 2. Write Your Content
Edit the markdown file. Make sure the front-matter metadata at the top is intact:
```markdown
---
title: "Understanding Policy Gradients"
date: 2026-09-03
reading_time: 5
---

Write your thoughts here in standard Markdown...
```

**Supported Formatting:**
- Headings (`#`, `##`, `###`, `####`)
- Bold (`**text**`), italics (`*text*`, `_text_`), inline code (`` `code` ``), links (`[text](url)`)
- Fenced code blocks (` ```lang ... ``` `)
- Markdown tables (`| col | col |`) and horizontal rules (`---`)
- Lists (`* `, `- `, or `1. `) and blockquotes (`> `)
- Embedded HTML widgets (`<div>`, `<figure>`, `<video>`)
- **Math & LaTeX** via MathJax:
  - Inline: `$E_{x \sim p}[f(x)]$`
  - Block:
    ```markdown
    $$
    \nabla_\theta J(\theta) = \mathbb{E}[\nabla_\theta \log \pi_\theta(a|s) Q(s,a)]
    $$
    ```

### 3. Preview Locally
Run:
```bash
./preview.sh
```
This builds the site, watches source files for live rebuilds, and starts a localhost-only preview server at `http://127.0.0.1:8000`.

### 4. Run Tests & Checks
```bash
python3 -m unittest discover -s tests -v
bash -n build.sh new-post.sh preview.sh publish.sh
```

### 5. Publish to GitHub Pages
When you're happy with your changes:
```bash
./publish.sh "Add post on policy gradients"
```
Or use standard git commands:
```bash
./build.sh
git add <files>
git commit -m "New post: Policy Gradients"
git push origin main
```
Your post will be live at [prasoon1207.github.io](https://prasoon1207.github.io/) within 1-2 minutes!

---

## ⚽ Automatic FPL Mood Background

The background color of the website tints **green** (when beating the gameweek average) or **red** (when below it) based on your Fantasy Premier League team score.

- **Automated Updates**: Configured via [.github/workflows/update-fpl.yml](.github/workflows/update-fpl.yml) using GitHub Actions. It runs twice daily (at 06:00 and 18:00 UTC) to fetch the latest gameweek data from the FPL API and commit it to `fpl.json`.
- **Manual / Local Update**: Whenever you run `./preview.sh` or `./publish.sh`, it attempts to refresh `fpl.json` using `python3 scripts/update_fpl.py` (falling back gracefully when offline).
