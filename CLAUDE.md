# Notes for working on this repository

- This is Togetherings' version of Calibre-Web, a fork of iiab/calibre-web, which is itself a fork of
  janeczku/calibre-web. `.github/README.md` says what it adds.
- **Keep our changes small,** and in files of our own where that works, so that taking in IIAB's updates stays easy.
- **Nothing goes to iiab/calibre-web or janeczku/calibre-web** (pull requests, issues, or comments) without the owner's
  permission.
- **After taking in IIAB's changes,** check that a "Fixes #N" in their commits hasn't closed one of our issues.
- The Talking Pages reader in `cps/static/talking-pages/` comes from togetherings-org/talking-pages: update it with
  `scripts/update-talking-pages-reader.sh`, never by hand.
- **This project's `status` issue has only its version, what's next, and what's done**, in under 2,000 characters.
  Anything still to do gets its own issue, and reference goes in `docs/` (togetherings-org/plans' README, "Current
  progress").
- **New issues** get the labels in togetherings-org/plans' README: `planned` or `idea`, `from-owner` or `from-claude`,
  and a kind when one fits (`bug`, `accessibility`, `translation`, `documentation`, `help wanted`).
- **Test pictures never go in the repository** (`screenshots/`, `kolibri-screenshots/`,
  `games-page-screenshots/`).
- Words people see: plain words, sentence case, active voice, and the Oxford comma in English lists.
- Changes reach `master` (not `main`) through pull requests only; the owner merges.
