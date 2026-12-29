//! Compare exact source lines, including their terminators. Never reserialize TOML.
use serde::Serialize;

const MAX_CELLS: usize = 1 << 20;
const MAX_REGIONS: usize = 256;

#[derive(Serialize)]
pub(super) struct Region<'a> {
    start: usize,
    end: usize,
    line: usize,
    draft: &'a str,
    disk: &'a str,
    kind: &'static str,
}

struct Edit {
    start: usize,
    end: usize,
    // Byte lengths of this interval in the draft and on disk, respectively.
    lengths: [usize; 2],
}

fn matching_bytes<'a>(
    left: impl Iterator<Item = &'a str>,
    right: impl Iterator<Item = &'a str>,
) -> usize {
    left.zip(right)
        .take_while(|(a, b)| a == b)
        .map(|(line, _)| line.len())
        .sum()
}

fn edits(original: &str, other: &str, side: usize, out: &mut Vec<Edit>) {
    if original == other {
        return;
    }
    let start = matching_bytes(original.split_inclusive('\n'), other.split_inclusive('\n'));
    let suffix = matching_bytes(
        original[start..].split_inclusive('\n').rev(),
        other[start..].split_inclusive('\n').rev(),
    );
    let end = original.len() - suffix;
    let before = &original[start..end];
    let after = &other[start..other.len() - suffix];
    let edit = |start, end, added| {
        let mut lengths = [end - start; 2];
        lengths[side] = added;
        Edit {
            start,
            end,
            lengths,
        }
    };
    let block = edit(start, end, after.len());
    let left = before.split_inclusive('\n');
    let right = after.split_inclusive('\n');
    let rows = left.clone().count() + 1;
    let cols = right.clone().count() + 1;
    // Bound the table before collecting even the line slices. Pure insertions
    // and deletions need no alignment, even if they contain thousands of lines.
    if rows == 1 || cols == 1 || rows > MAX_CELLS / cols {
        out.push(block);
        return;
    }

    // Longest common suffix-subsequence lengths starting at each pair of
    // lines. The shorter dimension is at most sqrt(MAX_CELLS), so u16 fits.
    let left: Vec<_> = left.collect();
    let right: Vec<_> = right.collect();
    let mut lcs = vec![0u16; rows * cols];
    for i in (0..left.len()).rev() {
        for j in (0..right.len()).rev() {
            let at = i * cols + j;
            lcs[at] = if left[i] == right[j] {
                1 + lcs[at + cols + 1]
            } else {
                lcs[at + cols].max(lcs[at + 1])
            };
        }
    }

    let checkpoint = out.len();
    let (mut i, mut j, mut pos) = (0, 0, start);
    while i < left.len() || j < right.len() {
        let from = pos;
        let mut added = 0;
        while left.get(i) != right.get(j) {
            let at = i * cols + j;
            if j == right.len() || (i < left.len() && lcs[at + cols] >= lcs[at + 1]) {
                pos += left[i].len();
                i += 1;
            } else {
                added += right[j].len();
                j += 1;
            }
        }
        if from != pos || added != 0 {
            // Reserve half the region budget for each side, independent of
            // order. Fall back to the entire trimmed block, never drop edits.
            if out.len() - checkpoint == MAX_REGIONS / 2 {
                out.truncate(checkpoint);
                out.push(block);
                return;
            }
            out.push(edit(from, pos, added));
        }
        if i < left.len() {
            pos += left[i].len();
            i += 1;
            j += 1;
        }
    }
}

impl Edit {
    fn overlaps(&self, next: &Edit, draft: &str, disk: &str) -> bool {
        if next.start != self.end {
            return next.start < self.end;
        }
        // Adjacent changes are independent, except competing insertions or
        // an append that would run into a now-unterminated final line.
        (self.start == self.end && next.start == next.end)
            || [draft, disk]
                .into_iter()
                .zip(self.lengths)
                .any(|(text, len)| len != 0 && !text[..len].ends_with('\n'))
    }

    fn absorb(&mut self, next: Edit) {
        // Within each side edits never overlap. Each shared original byte
        // was therefore counted once as unchanged on the opposite side.
        let shared = self.end.min(next.end) - next.start;
        for (len, extra) in self.lengths.iter_mut().zip(next.lengths) {
            *len = *len + extra - shared;
        }
        self.end = self.end.max(next.end);
    }
}

pub(super) fn regions<'a>(
    original: &str,
    mut draft: &'a str,
    mut disk: &'a str,
) -> Vec<Region<'a>> {
    let mut changes = Vec::new();
    edits(original, draft, 0, &mut changes);
    edits(original, disk, 1, &mut changes);
    changes.sort_unstable_by_key(|edit| (edit.start, edit.end));

    let mut regions = Vec::new();
    let mut changes = changes.into_iter().peekable();
    let mut previous = 0..0;
    let mut line = 1;
    while let Some(mut edit) = changes.next() {
        let gap = edit.start - previous.end;
        draft = &draft[gap..];
        disk = &disk[gap..];
        while let Some(next) = changes.next_if(|next| edit.overlaps(next, draft, disk)) {
            edit.absorb(next);
        }
        line += original[previous.start..edit.start].matches('\n').count();
        previous = edit.start..edit.end;
        let before = &original[edit.start..edit.end];
        let (left, draft_tail) = draft.split_at(edit.lengths[0]);
        let (right, disk_tail) = disk.split_at(edit.lengths[1]);
        draft = draft_tail;
        disk = disk_tail;
        regions.push(Region {
            start: edit.start,
            end: edit.end,
            line,
            draft: left,
            disk: right,
            kind: if left == right {
                "same"
            } else if left == before {
                "disk"
            } else if right == before {
                "draft"
            } else {
                "conflict"
            },
        });
    }
    regions
}

#[cfg(test)]
mod tests {
    use super::*;

    fn reconstruct(original: &str, draft: &str, disk: &str) {
        let changes = regions(original, draft, disk);
        assert!(changes.len() <= MAX_REGIONS);
        let (mut left, mut right) = (String::new(), String::new());
        let mut at = 0;
        for change in changes {
            let gap = &original[at..change.start];
            let before = &original[change.start..change.end];
            assert!(before != change.draft || before != change.disk);
            for offset in [change.start, change.end] {
                assert!(
                    offset == 0 || offset == original.len() || original[..offset].ends_with('\n')
                );
            }
            assert_eq!(
                change.line,
                1 + original[..change.start].matches('\n').count()
            );
            left.push_str(gap);
            right.push_str(gap);
            left.push_str(change.draft);
            right.push_str(change.disk);
            at = change.end;
        }
        left.push_str(&original[at..]);
        right.push_str(&original[at..]);
        assert_eq!(left, draft);
        assert_eq!(right, disk);
    }

    #[test]
    fn reconstructs_both_sides_across_repeated_lines_and_empty_ranges() {
        let sources = [
            "",
            "\n",
            "α",
            "α\n",
            "α\r\n",
            "b\n",
            "α\nb",
            "α\nb\n",
            "α\nα\n",
            "b\nα\n",
            "α\n\nb\n",
            "α\nb\nα\n",
            "b\nα\nb\n",
            "# 注\r\nα\nb\nc\n",
            "α\nb\nc\nd\n",
        ];
        for original in sources {
            for draft in sources {
                for disk in sources {
                    reconstruct(original, draft, disk);
                }
            }
        }
    }

    #[test]
    fn adjacent_changes_stay_separate_and_equal_edits_are_shared() {
        let changes = regions(
            "# α\r\na\r\nb\r\nc\r\nd",
            "# α\r\n一\r\nb\r\nc\r\nd\n",
            "# α\r\na\r\n二\r\nc\r\nd\n",
        );
        let [a, b, d] = &changes[..] else {
            panic!("expected three edits")
        };
        assert_eq!(
            (a.start, a.end, a.line, a.kind, a.draft, a.disk),
            (6, 9, 2, "draft", "一\r\n", "a\r\n")
        );
        assert_eq!((b.start, b.end, b.line, b.kind), (9, 12, 3, "disk"));
        assert_eq!((d.start, d.end, d.line, d.kind), (15, 16, 5, "same"));
    }

    #[test]
    fn conflicting_insertions_deletions_and_unterminated_appends_stay_atomic() {
        for (original, draft, disk, start, end) in [
            ("a\nb\n", "a\nx\nb\n", "a\ny\nb\n", 2, 2),
            ("a\nb\nc\nd\n", "d\n", "a\nb\nx\nc\nd\n", 0, 6),
            ("a\nb\nc\nd\n", "a\nc\nd\n", "a\nx\nd\n", 2, 6),
            ("a\nb\n", "a\nb", "a\nb\nc\n", 2, 4),
        ] {
            reconstruct(original, draft, disk);
            let changes = regions(original, draft, disk);
            let [change] = &changes[..] else {
                panic!("expected one conflict")
            };
            assert_eq!(
                (change.start, change.end, change.kind),
                (start, end, "conflict")
            );
        }
    }

    #[test]
    fn excessive_alignment_or_fragmentation_preserves_context_and_all_bytes() {
        for (before, after) in [
            ("\n".repeat(250_000), "b\n".repeat(120_000)),
            ("a\n=\n".repeat(200), "b\n=\n".repeat(200)),
        ] {
            let original = format!("#\n{before}end");
            let draft = format!("#\n{after}end");
            let disk = format!("#\n{before}end\n");
            reconstruct(&original, &draft, &disk);
            let changes = regions(&original, &draft, &disk);
            assert_eq!((changes[0].start, changes[0].kind), (2, "draft"));
            assert_eq!(changes.last().unwrap().kind, "disk");
        }
    }
}
