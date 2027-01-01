use super::*;
use std::{sync::Barrier, thread};

#[test]
fn concurrent_jobs_cannot_overbook_the_last_cache_slot() {
    let budget = Budget::new(11);
    let gate = Barrier::new(8);
    thread::scope(|scope| {
        for _ in 0..8 {
            scope.spawn(|| {
                gate.wait();
                let kept = budget.replace(0, 6);
                gate.wait();
                let peak = budget.used.load(Relaxed);
                gate.wait();
                assert_eq!(peak, 6);
                if kept {
                    budget.replace(6, 0);
                }
            });
        }
    });
    assert_eq!(budget.bypasses.load(Relaxed), 7);
    assert_eq!(budget.used.load(Relaxed), 0);
}

fn status(frame: u64) -> Status {
    let grant = Grant {
        owner: None,
        generation: Revision(0),
    };
    Status {
        target: Target {
            instance: Instance {
                boot: BootId::new(1).unwrap(),
                keeper: KeeperId::new(2).unwrap(),
            },
            pane: PaneId::new(3).unwrap(),
            occupant: Revision(1),
            run: RunId::new(4).unwrap(),
            attempt: AttemptId::new(5).unwrap(),
        },
        frame: Revision(frame),
        size: Size { cols: 30, rows: 3 },
        grants: Grants {
            writer: grant,
            size: grant,
        },
        pid: 123,
        foreground: None,
        exit: None,
        eof: false,
        reply_gap: false,
    }
}

#[test]
fn denied_image_upgrade_lends_pixels_without_losing_the_text_reservation() {
    static POOL: LazyLock<Budget> = LazyLock::new(|| Budget::new(4096));
    let mut projection = Projection::new(&POOL);
    let mut vt = Terminal::new(30, 3).unwrap();
    vt.feed(b"ready\x1b_Ga=T,f=24,s=1,v=1,i=7,c=1,r=1,C=1,q=2;809q\x1b\\")
        .unwrap();
    let mut render = |pixels| {
        let Outcome::Viewport(view) = projection
            .render(&vt, status(1), None, None, false, pixels)
            .unwrap()
        else {
            panic!()
        };
        view.validate().unwrap();
        view
    };
    let text = render(false);
    assert_eq!(text.images, Some(ImageUpdate::Omitted));
    let bytes = text.lengths.iter().sum::<u32>();
    assert_eq!(POOL.used.load(Relaxed), bytes);
    let rest = POOL.limit - bytes;
    assert!(POOL.replace(0, rest));
    let full = render(true);
    assert_eq!(full.packets, text.packets);
    assert_eq!(POOL.bypasses.load(Relaxed), 1);
    assert_eq!(POOL.used.load(Relaxed), POOL.limit);
    let pin = CachePin {
        target: text.target,
        cached_frame: text.frame,
        evictions: Revision(0),
    };
    assert_eq!(
        projection.release(pin),
        Ok(Outcome::CacheReleased(CacheReleased {
            pin,
            encoded_bytes: bytes
        }))
    );
    assert_eq!(POOL.used.load(Relaxed), rest);
    assert!(POOL.replace(rest, 0));
    let Some(ImageUpdate::Draw(scene)) = full.images else {
        panic!()
    };
    assert_eq!(scene.sources[0].pixels.as_slice(), &[243, 79, 106]);
}

#[test]
fn growth_under_pressure_preserves_delivery_then_rebases_without_a_viewer_ack() {
    static POOL: LazyLock<Budget> = LazyLock::new(|| Budget::new(4096));
    let mut projection = Projection::new(&POOL);
    let mut vt = Terminal::new(30, 3).unwrap();
    let render = |projection: &mut Projection, vt: &Terminal, frame, base| {
        let Outcome::Viewport(view) = projection
            .render(vt, status(frame), base, None, false, true)
            .unwrap()
        else {
            panic!()
        };
        view.validate().unwrap();
        view
    };
    let text = |frame: &Viewport, index: usize| {
        decode_row(&frame.packets[index], frame.size, frame.frame, true)
            .unwrap()
            .1
            .text
    };
    vt.feed(b"retained\r\nfirst\r\nsecond\r\nthird").unwrap();
    let held = render(&mut projection, &vt, 1, None);
    let bytes: u32 = held.lengths.iter().sum();
    assert_eq!(POOL.used.load(Relaxed), bytes);
    // Other jobs occupy the exact remaining space. Replacing a same-size
    // cut can still reuse its charge, but growing by one byte cannot.
    let reserved = POOL.limit - bytes;
    assert!(POOL.replace(0, reserved));
    vt.feed(b"\rThird").unwrap();
    let same = render(&mut projection, &vt, 2, Some(held.frame));
    assert_eq!(same.base, Some(held.frame));
    assert_eq!(POOL.bypasses.load(Relaxed), 0);
    vt.feed(b"!").unwrap();
    let diff = render(&mut projection, &vt, 3, Some(same.frame));
    assert_eq!(diff.base, Some(same.frame));
    assert_eq!(text(&diff, 0), "Third!");
    assert_eq!(POOL.used.load(Relaxed), reserved);
    assert_eq!(POOL.bypasses.load(Relaxed), 1);
    assert!(projection.deadline().is_none());
    vt.feed(b"?").unwrap();
    let full = render(&mut projection, &vt, 4, Some(diff.frame));
    assert_eq!(full.base, None);
    assert_eq!(text(&full, 2), "Third!?");
    assert_eq!(POOL.bypasses.load(Relaxed), 2);
    assert_eq!(vt.history_len().unwrap(), 1);
    POOL.replace(reserved, 0);
    let hot = render(&mut projection, &vt, 4, None);
    assert_eq!(hot.packets, full.packets);
    assert_eq!(POOL.used.load(Relaxed), hot.lengths.iter().sum::<u32>());
    vt.feed(b"\r\x1b[K").unwrap();
    let shorter = render(&mut projection, &vt, 5, Some(hot.frame));
    assert_eq!(shorter.base, Some(hot.frame));
    assert!(POOL.used.load(Relaxed) < bytes);
    let pin = CachePin {
        target: shorter.target,
        cached_frame: shorter.frame,
        evictions: projection.evictions,
    };
    let encoded_bytes = POOL.used.load(Relaxed);
    assert_eq!(
        projection.release(pin),
        Ok(Outcome::CacheReleased(CacheReleased { pin, encoded_bytes }))
    );
    assert_eq!(POOL.used.load(Relaxed), 0);
    assert_eq!(text(&shorter, 0), "");
    vt.feed(b"next").unwrap();
    let rebuilt = render(&mut projection, &vt, 6, Some(shorter.frame));
    assert_eq!(rebuilt.base, None);
    assert_eq!(text(&rebuilt, 2), "next");
    assert_eq!(vt.history_len().unwrap(), 1);

    // Even a reader parked between the fill and entering poll wakes. No
    // owner consumes the other owner's edge, and relief cannot erase it.
    let mut other = Projection::new(&POOL);
    let second = render(&mut other, &vt, 6, None);
    let stale = CachePin {
        cached_frame: second.frame,
        evictions: other.evictions,
        ..pin
    };
    let ready = |p: &Projection| {
        let mut fd = libc::pollfd {
            fd: p.pressure_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        // SAFETY: one pollfd and its owner is borrowed throughout the call.
        unsafe { libc::poll(&mut fd, 1, 0) == 1 }
    };
    assert!(!ready(&projection));
    POOL.set_pressure(true);
    assert!(ready(&projection));
    projection.expire(Instant::now(), true);
    assert_eq!(projection.pressure_fd(), -1);
    assert_eq!(POOL.used.load(Relaxed), second.lengths.iter().sum::<u32>());
    let bypasses = POOL.bypasses.load(Relaxed);
    for (frame, suffix) in [(7, "1"), (8, "2")] {
        vt.feed(suffix.as_bytes()).unwrap();
        let transient = render(&mut projection, &vt, frame, Some(Revision(frame - 1)));
        assert_eq!(transient.base, None);
        assert!(text(&transient, 2).ends_with(suffix));
        assert!(projection.deadline().is_none());
    }
    assert_eq!(POOL.bypasses.load(Relaxed), bypasses + 2);
    assert_eq!(text(&second, 2), "next");
    assert_eq!(vt.history_len().unwrap(), 1);
    POOL.set_pressure(false);
    assert!(ready(&other));
    other.expire(Instant::now(), true);
    assert_eq!(other.release(stale), Err(Refusal::Stale));
    assert_eq!(POOL.used.load(Relaxed), 0);
    let new = render(&mut projection, &vt, 8, Some(rebuilt.frame));
    assert_eq!(new.base, None);
    assert_eq!(text(&new, 2), "next12");
    assert!(!ready(&projection));
    assert!(projection.deadline().is_some());
    POOL.set_pressure(true);
    assert!(ready(&projection));
    drop(projection);
    assert_eq!(POOL.used.load(Relaxed), 0);
    assert_eq!(text(&held, 2), "third");
}
