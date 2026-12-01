# Branch hygiene

Lossless burn-down of stale branches, census of 2026-10-11 against `main`.
453 non-default branches were classified; 10 with an open pull request
are kept and not listed.

| List | Mode | Branches |
| --- | --- | --- |
| `W1_DELETE_MERGED_20261011.tsv` | delete | 134 |
| `W2_ARCHIVE_SUPERSEDED_20261011.tsv` | archive | 191 |
| `W3_ARCHIVE_EVOLVED_20261011.tsv` | archive | 105 |
| `W4_ARCHIVE_NEVER_LANDED_20261011.tsv` | archive | 13 |

Run a list with **Actions → Branch hygiene (lossless) → Run workflow**: first with
`execute` off (dry run), then on. `scripts/branch_hygiene_delete.py` re-checks every
branch at run time and skips it unless its head is still the census SHA, it is not
protected and has no open pull request, and:

- `delete`: every commit is on `main`, or a merged pull request has this exact head
  (the commits stay reachable as `refs/pull/<n>/head`);
- `archive`: the head is first tagged `archive/<branch>` and the tag is read back.

Restore any branch with the command in the run's receipt:
`git push origin <sha>:refs/heads/<branch>` (for archived ones the tag also works:
`git push origin archive/<branch>:refs/heads/<branch>`).

Run `W4_ARCHIVE_NEVER_LANDED` only after its branches are reviewed for
unlanded fixes.

## W14 wave folder, 2026-11-28 (proposal under HOLD #1860)

The 20261011 lists above are stale: the history rewrite of 2026-10-13 moved
most of their heads, so the script skips those rows (`head_moved_since_triage`).
The current lists are in `w14/`. They are kept in their own folder because they
re-list branches that also appear in the stale top-level lists; the unit tests
check that every list is well formed and that no branch repeats within a folder.

| List | Mode | Branches | Review first |
| --- | --- | --- | --- |
| `w14/W2_ARCHIVE_SUPERSEDED_20261025.tsv` | archive | 59 | no |
| `w14/W3_ARCHIVE_EVOLVED_20261025.tsv` | archive | 227 | no |
| `w14/W14_ARCHIVE_SUPERSEDED_20261123.tsv` | archive | 14 | no |
| `w14/W14_ARCHIVE_EVOLVED_20261123.tsv` | archive | 12 | no |
| `w14/W4_ARCHIVE_NEVER_LANDED_20261025.tsv` | archive | 21 | yes |
| `w14/W14_ARCHIVE_UNLANDED_20261123.tsv` | archive | 19 | yes |

- W2/W3/W4 20261025 come from the W8 exact-head census of 2026-10-25 (one W4 row
  already gone on GitHub was dropped).
- W14 classifies the 45 branches the W8 lists did not cover. Every touched
  file was blob-compared with `main`, and the owner's closing comment was read
  where one exists. SUPERSEDED: closed as superseded (e.g. the G-family shards
  by #2665, the Black lanes by #2747 to #2751). EVOLVED: `main` has moved past
  every differing file. UNLANDED: files that are not on `main`, plus 2 branches
  with no common ancestor.

Every row is archive mode: the head is tagged `archive/<branch>` and read back
before the branch is removed.

`w14/PROPOSED_20261128.queue` names the four lists that need no review. Merging
this folder executes nothing. Dispatch the queue only after the owner records a
go in #1860, first as a dry run. A `.queue` file names `.tsv` files in its own
folder and runs them in order as one job, and the receipt records which list
each row came from.
