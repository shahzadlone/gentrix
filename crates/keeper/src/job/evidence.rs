//! Read one parser cut. In particular, do not use a viewer projection,
//! scrollback, the OSC title, a provider session or the completion ledger.
use super::*;

const REGION: u16 = 8;

impl Owner {
    pub(super) fn evidence(&mut self, screen: bool) -> Result<Outcome, Refusal> {
        let foreground = self.pty.foreground().ok();
        self.observe_report_group(foreground);
        let (reporter, session_claim) = self.reporter.claims();
        let claims = self.terminal.report_evidence();
        let (source, state) = if self.exit.is_some() || self.eof {
            (EvidenceSource::Ended, None)
        } else if reporter.is_some() {
            (EvidenceSource::Reporter, reporter)
        } else if claims.root.is_some() {
            (EvidenceSource::Osc, claims.root)
        } else {
            (EvidenceSource::Unknown, None)
        };
        let mut sample = ProgramEvidence {
            target: self.target,
            frame: self.frame,
            exit: self.exit,
            eof: self.eof,
            foreground,
            reporter,
            session_claim,
            root: claims.root,
            last_change: claims.last_change,
            working_helpers: claims.working_helpers,
            blocked_helpers: claims.blocked_helpers,
            evicted: claims.evicted,
            source,
            state,
            screen: ScreenHint {
                version: 1,
                status: ScreenCheck::NotRequested,
                program: None,
                first_row: None,
                last_row: None,
                rule: None,
                row: None,
            },
        };
        // The keeper gates this second read on process evidence and verifies
        // it again before disclosure. A report arriving meanwhile still wins.
        if screen
            && source == EvidenceSource::Unknown
            && foreground.is_some()
            && !matches!(
                sample.last_change,
                Some(ReportChange::Prompt | ReportChange::Clear)
            )
        {
            inspect(&self.terminal, self.size.rows, &mut sample.screen)?;
        }
        Ok(Outcome::ProgramEvidence(Box::new(sample)))
    }
}

fn inspect(terminal: &Terminal, rows: u16, hint: &mut ScreenHint) -> Result<(), Refusal> {
    let start = rows.saturating_sub(REGION);
    hint.first_row = Some(start + 1);
    hint.last_row = Some(rows);
    hint.status = ScreenCheck::NoMatch;
    if let Some((y, text)) = terminal.live_footer(REGION).map_err(|_| Refusal::Offline)?
        && let Some(rule) = classify(text.trim_matches(' '))
    {
        hint.status = ScreenCheck::Matched;
        hint.rule = Some(rule);
        hint.row = Some(y + 1);
    }
    Ok(())
}

fn classify(line: &str) -> Option<ScreenRule> {
    if line.eq_ignore_ascii_case("Press enter to confirm or esc to cancel")
        || line.eq_ignore_ascii_case("Enter to confirm · Esc to cancel")
    {
        return Some(ScreenRule::Confirmation);
    }
    // Require both an elapsed counter and an interrupt control on an
    // activity line. A clock, an animated glyph or an idle prompt alone
    // has no lifecycle meaning. Do not parse user prose as an activity.
    let timer = line
        .strip_prefix("• Working (")
        .or_else(|| line.strip_prefix("◦ Working ("))?
        .strip_suffix("s • esc to interrupt)")?;
    let seconds = timer.rsplit_once(' ').map_or(timer, |(_, seconds)| seconds);
    let number = |s: &str| !s.is_empty() && s.len() <= 6 && s.bytes().all(|b| b.is_ascii_digit());
    if !number(seconds) {
        return None;
    }
    if let Some((minutes, _)) = timer.rsplit_once(' ')
        && !minutes.strip_suffix('m').is_some_and(number)
    {
        return None;
    }
    Some(ScreenRule::Interrupt)
}
