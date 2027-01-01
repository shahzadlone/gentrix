//! Private restart review. No terminal output, process walk or grant request.
use super::*;

#[derive(Serialize)]
struct Progress {
    exit: Option<i32>,
    eof: bool,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Task {
    #[serde(flatten)]
    placement: placements::TaskPlacement,
    #[serde(flatten)]
    progress: Progress,
    owner_unavailable: Option<bool>,
}

#[derive(Serialize)]
struct Volatile {
    operation: OperationId,
    target: Target,
    status: Option<Progress>,
}

#[derive(Serialize)]
struct Impact {
    instance: Instance,
    revision: Revision,
    sequence: Revision,
    programs: usize,
    tasks: Vec<Task>,
    temporary: Option<Vec<Volatile>>,
}

// Temporary sessions are not in the layout feed. Even a fully drained
// session loses its only record when the keeper goes away.
fn temporary(client: &mut Client) -> io::Result<Option<Vec<Volatile>>> {
    if !client.supports("storage.temporary") {
        return Ok(None);
    }
    let sessions = client.temporaries()?;
    let mut records = Vec::with_capacity(sessions.len());
    for session in sessions {
        let target = session.target;
        let status = match client.request(Action::Wait { target, millis: 0 })? {
            Outcome::Status(s) if s.target == target => Some(Progress {
                exit: s.exit,
                eof: s.eof,
            }),
            Outcome::Refused(_) => None,
            _ => return Err(invalid()),
        };
        records.push(Volatile {
            operation: session.operation,
            target,
            status,
        });
    }
    Ok(Some(records))
}

pub(super) fn show(client: &mut Client) -> io::Result<()> {
    let cut = events::observe(client, None)?;
    let losses = client.supports("run.interruptions");
    let mut tasks = Vec::new();
    // The event snapshot supplies program observations in layout order,
    // including removed panes last. Verify the complete join before filtering.
    let mut programs = cut.programs.iter();
    placements::visit(&cut.layout, |placement| {
        let program = programs
            .next()
            .filter(|p| p.target == placement.target)
            .ok_or_else(invalid)?;
        if program.exit.is_none() || !program.eof {
            tasks.push(Task {
                placement,
                progress: Progress {
                    exit: program.exit,
                    eof: program.eof,
                },
                owner_unavailable: losses.then_some(program.owner_loss.is_some()),
            });
        }
        Ok(())
    })?;
    if programs.next().is_some() {
        return Err(invalid());
    }
    print_private(&Impact {
        instance: cut.layout.instance,
        revision: cut.layout.revision,
        sequence: cut.cursor.sequence,
        programs: cut.programs.len(),
        tasks,
        temporary: temporary(client)?,
    })
}
