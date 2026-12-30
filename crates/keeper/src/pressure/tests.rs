use super::*;
use PressureSignal::*;

#[test]
fn shared_group_notifies_all_observers_only_on_episode_changes() {
    use std::os::fd::AsRawFd;
    let id = (Revision(3), Revision(4));
    let first = RunId::new(1).unwrap();
    let second = RunId::new(2).unwrap();
    let levels: Levels = vec![id].into();
    let monitor = Monitor::default();
    let mut detector = Detector::default();
    let mut publish = |t, available| {
        let zone = detector.host(t, host(available, 90));
        monitor.publish(Cut {
            start_ms: Revision(t),
            end_ms: Revision(t),
            host: PressureZone {
                unknown: vec![],
                disabled: vec![],
                episode: None,
            },
            keeper: Some(levels.clone()),
            leaders: BTreeMap::from([(first, levels.clone()), (second, levels.clone())]),
            builds: vec![],
            groups: BTreeMap::from([(id, zone)]),
        });
        let state = monitor.0.lock().unwrap();
        (state.revision.0, state.alerts.clone())
    };
    let awake = |fd: &std::fs::File| {
        let mut pfd = libc::pollfd {
            fd: fd.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        // SAFETY: one initialized pollfd with a live descriptor.
        unsafe { libc::poll(&mut pfd, 1, 0) == 1 }
    };
    assert_eq!(publish(0, 11).0, 1);
    let listener = || monitor.0.lock().unwrap().changed.listen().unwrap();
    let (a, b) = (listener(), listener());
    for t in [2000, 4000] {
        assert_eq!(publish(t, 10).0, 1);
    }
    assert!(!awake(&a) && !awake(&b));
    let (revision, notices) = publish(6000, 9);
    assert_eq!(revision, 2);
    assert!(awake(&a) && awake(&b));
    assert_eq!(notices.len(), 1);
    let scope = notices[0].group.as_ref().unwrap();
    assert!(scope.keeper);
    assert_eq!(scope.runs, [first, second]);
    let next = listener();
    for t in [8000, 10000, 12000] {
        assert_eq!(publish(t, 2).0, 2);
    }
    assert!(!awake(&next));
    let (revision, critical) = publish(14000, 1);
    assert!(awake(&next) && critical[0].critical);
    assert_eq!(revision, 3);
    assert_eq!(critical[0].opened_ms, notices[0].opened_ms);
    for t in (16..=26).step_by(2) {
        assert_eq!(publish(t * 1000, 60).0, 4);
    }
    let (revision, clear) = publish(28000, 80);
    assert_eq!(revision, 5);
    assert!(clear.is_empty());
}

#[test]
fn cache_pressure_tracks_the_keeper_ancestors_and_host_not_an_isolated_leader() {
    let keeper = (Revision(1), Revision(2));
    let parent = (Revision(1), Revision(3));
    let guest = (Revision(1), Revision(4));
    let mut detector = Detector::default();
    let clear = detector.host(0, host(80, 80));
    for t in [2, 4, 6] {
        detector.host(t * 1000, host(1, 80));
    }
    let active = detector.host(8000, host(1, 80));
    let mut cut = Cut {
        start_ms: Revision(8000),
        end_ms: Revision(8000),
        host: clear.clone(),
        keeper: Some(vec![keeper, parent].into()),
        leaders: BTreeMap::from([(RunId::new(1).unwrap(), vec![guest, parent].into())]),
        builds: vec![],
        groups: BTreeMap::from([
            (keeper, clear.clone()),
            (parent, clear.clone()),
            (guest, active.clone()),
        ]),
    };
    assert_eq!(cut.alerts().len(), 1);
    assert_eq!(cut.cache_pressure(), Some(false));
    cut.groups.insert(parent, active.clone());
    assert_eq!(cut.cache_pressure(), Some(true));
    for t in (10..=20).step_by(2) {
        cut.groups
            .insert(parent, detector.host(t * 1000, host(80, 80)));
        assert_eq!(cut.cache_pressure(), Some(true));
    }
    cut.groups
        .insert(parent, detector.host(22000, host(80, 80)));
    assert_eq!(cut.cache_pressure(), Some(false));
    cut.keeper = None;
    assert_eq!(cut.cache_pressure(), None);
    cut.host = active;
    assert_eq!(cut.cache_pressure(), Some(true));
}

#[test]
fn lost_membership_retains_the_episode_but_never_the_old_action() {
    let mut sampler = Sampler::default();
    let run = RunId::new(5).unwrap();
    let id = (Revision(1), Revision(2));
    let sample = MemoryGroup {
        device: id.0,
        inode: id.1,
        current_bytes: Some(Revision(96)),
        max: Some(MemoryLimit::Bytes(Revision(100))),
        high: None,
        swap_max: None,
        swap_current_bytes: None,
        stalls: host(90, 90).stalls,
        high_events: None,
        oom_events: None,
        oom_kills: None,
    };
    let monitor = Monitor::default();
    let mut publish = |now, placed, live| {
        let mut leaders = BTreeMap::new();
        let mut unknown = BTreeSet::new();
        if placed {
            leaders.insert(run, vec![id].into());
        } else if live {
            unknown.insert(run);
        }
        // Even a sampled counter is not evidence of membership.
        let groups = sampler.classify(
            now,
            BTreeMap::from([(id, sample)]),
            None,
            &leaders,
            &unknown,
            &[],
        );
        monitor.publish(Cut {
            start_ms: Revision(now),
            end_ms: Revision(now + 1),
            host: sampler.host.host(now, host(80, 80)),
            keeper: None,
            leaders,
            builds: vec![],
            groups,
        });
        let state = monitor.0.lock().unwrap();
        (state.revision, state.alerts.clone())
    };
    for t in [0, 2, 4] {
        assert!(publish(t * 1000, true, true).1.is_empty());
    }
    assert!(publish(6000, false, true).1.is_empty());
    for t in [8, 10, 12] {
        assert!(publish(t * 1000, true, true).1.is_empty());
    }
    let (active, first) = publish(14000, true, true);
    assert_eq!(first[0].group.as_ref().unwrap().runs, [run]);
    let (paused, lost) = publish(16000, false, true);
    assert!(paused > active);
    assert_eq!(lost[0].opened_ms, first[0].opened_ms);
    assert!(lost[0].group.as_ref().unwrap().runs.is_empty());
    assert_eq!(lost[0].reasons[0].phase, PressurePhase::Unknown);
    assert_eq!(publish(18000, false, true).0, paused);
    assert_eq!(publish(20000, true, true).1, first);
    assert!(publish(22000, false, false).1.is_empty());
    assert!(publish(24000, true, true).1.is_empty());
    let state = monitor.0.lock().unwrap();
    assert_eq!(
        state.remaining(Revision(24000 + MAX_GAP_MS)),
        Ok(Duration::from_millis(1))
    );
    assert_eq!(
        state.remaining(Revision(24001 + MAX_GAP_MS)),
        Err(Refusal::Offline)
    );
}

#[test]
fn separate_build_alerts_deduplicate_parents_and_never_make_the_caller_a_member() {
    let mut sampler = Sampler::default();
    let owner = (Revision(1), Revision(41));
    let parent = (Revision(1), Revision(42));
    let run = RunId::new(5).unwrap();
    let origin = |n| BuildOrigin {
        run,
        build: OperationId::new(n).unwrap(),
        device: Revision(1),
        inode: Revision(n as u64),
        requested: MemoryBudget {
            high: Revision(90),
            max: Revision(100),
            swap: Revision(0),
        },
    };
    let first = origin(10);
    let second = origin(11);
    let leaf = (first.device, first.inode);
    let other = (second.device, second.inode);
    let sample = |id: GroupId, charge| {
        (
            id,
            MemoryGroup {
                device: id.0,
                inode: id.1,
                current_bytes: Some(Revision(charge)),
                max: Some(MemoryLimit::Bytes(Revision(100))),
                high: None,
                swap_max: None,
                swap_current_bytes: None,
                stalls: host(90, 90).stalls,
                high_events: None,
                oom_events: None,
                oom_kills: None,
            },
        )
    };
    let mut at = |t, builds: Vec<(BuildOrigin, Option<Levels>)>| {
        let levels: Levels = vec![owner].into();
        let leaders = BTreeMap::from([(run, levels.clone())]);
        let groups = sampler.classify(
            t,
            BTreeMap::from([
                sample(owner, 10),
                sample(parent, 98),
                sample(leaf, 97),
                sample(other, 1),
            ]),
            Some(&levels),
            &leaders,
            &BTreeSet::new(),
            &builds,
        );
        let cut = Cut {
            start_ms: Revision(t),
            end_ms: Revision(t),
            host: sampler.host.host(t, host(90, 90)),
            keeper: Some(levels),
            leaders,
            groups,
            builds,
        };
        assert_eq!(cut.cache_pressure(), Some(false));
        cut.alerts()
    };
    let placed = || {
        vec![
            (first, Some(vec![leaf, parent].into())),
            (second, Some(vec![other, parent].into())),
        ]
    };
    for t in [0, 2000, 4000] {
        assert!(at(t, placed()).is_empty());
    }
    let alerts = at(6000, placed());
    assert_eq!(alerts.len(), 2);
    let leaf_group = alerts[0].group.as_ref().unwrap();
    assert_eq!(leaf_group.builds, [first]);
    assert!(leaf_group.runs.is_empty());
    assert_eq!(alerts[1].group.as_ref().unwrap().builds, [first, second]);
    let mut lost = placed();
    lost[0].1 = None;
    let unknown = at(8000, lost);
    assert_eq!(unknown[0].reasons[0].phase, PressurePhase::Unknown);
    assert!(unknown[0].group.as_ref().unwrap().builds.is_empty());
    assert_eq!(unknown[1].group.as_ref().unwrap().builds, [second]);
    assert_eq!(at(10000, placed()), alerts);
    assert!(at(12000, vec![]).is_empty());
}

fn host(ram: u64, swap: u64) -> HostMemory {
    HostMemory {
        total_bytes: Some(Revision(100)),
        available_bytes: Some(Revision(ram)),
        swap_total_bytes: Some(Revision(100)),
        swap_free_bytes: Some(Revision(swap)),
        stalls: MemoryStalls {
            some: None,
            full: None,
        },
    }
}

fn episode(zone: PressureZone, signal: PressureSignal) -> PressureEpisode {
    let alarm = zone.episode.unwrap();
    assert_eq!(alarm.reasons.len(), 1);
    assert_eq!(alarm.reasons[0].signal, signal);
    alarm
}

#[test]
fn a_spike_is_not_an_episode_and_types_cannot_borrow_dwell() {
    let mut d = Detector::default();
    for (t, ram, swap) in [(0, 1, 70), (2, 1, 70), (4, 90, 0), (6, 90, 0), (8, 90, 0)] {
        assert!(d.host(t * 1000, host(ram, swap)).episode.is_none());
    }
    let alarm = episode(d.host(10_000, host(90, 0)), SwapFree);
    assert_eq!(alarm.opened_ms, Revision(10_000));
    assert_eq!(alarm.reasons[0].since_ms, Revision(4000));
    assert!(alarm.critical);
    let mut d = Detector::default();
    for t in 0..=10 {
        let mut sample = host(90, 0);
        sample.swap_total_bytes = Some(Revision(0));
        let read = d.host(t * 1000, sample);
        assert!(read.disabled.contains(&SwapFree));
        assert!(read.episode.is_none());
    }
}

#[test]
fn escalation_is_in_place_and_only_sustained_relief_rearms() {
    let mut d = Detector::default();
    for t in [0, 2000, 4000, 5999] {
        assert!(d.host(t, host(12, 50)).episode.is_none());
    }
    let warning = episode(d.host(6000, host(12, 50)), Available);
    assert!(!warning.critical);
    for t in [8, 10, 12] {
        let current = episode(d.host(t * 1000, host(4, 60)), Available);
        assert_eq!(current.opened_ms, warning.opened_ms);
        assert!(!current.critical);
    }
    let escalated = episode(d.host(14_000, host(4, 60)), Available);
    assert!(escalated.critical);
    assert_eq!(escalated.opened_ms, warning.opened_ms);
    for t in [16, 18, 20, 22, 24, 26] {
        let current = episode(d.host(t * 1000, host(18, 60)), Available);
        assert_eq!(current.reasons[0].phase, PressurePhase::Recovering);
    }
    // The intermediate band is not proof of recovery.
    assert!(episode(d.host(28_000, host(16, 60)), Available).critical);
    for t in [30, 32, 34, 36, 38, 40] {
        assert_eq!(
            episode(d.host(t * 1000, host(18, 60)), Available).opened_ms,
            warning.opened_ms
        );
    }
    assert!(d.host(42_000, host(18, 60)).episode.is_none());
    for t in [44, 46, 48] {
        assert!(d.host(t * 1000, host(12, 60)).episode.is_none());
    }
    let again = episode(d.host(50_000, host(12, 60)), Available);
    assert_ne!(again.opened_ms, warning.opened_ms);
    assert!(!again.critical);
}

#[test]
fn missing_samples_suspend_evidence_without_clearing_an_active_warning() {
    let mut d = Detector::default();
    let mut missing = host(0, 90);
    missing.available_bytes = None;
    for t in [0, 2, 4, 10, 12, 14] {
        assert!(d.host(t * 1000, host(11, 90)).episode.is_none());
    }
    let gap = d.host(16_000, missing);
    assert!(gap.unknown.contains(&Available) && gap.episode.is_none());
    for t in [18, 20, 22] {
        assert!(d.host(t * 1000, host(11, 90)).episode.is_none());
    }
    let active = episode(d.host(24_000, host(11, 90)), Available);
    for t in [26, 28, 30, 32] {
        d.host(t * 1000, host(50, 90));
    }
    let unknown = episode(d.host(34_000, missing), Available);
    assert_eq!(unknown.reasons[0].phase, PressurePhase::Unknown);
    assert_eq!(unknown.reasons[0].basis_points, None);
    for t in [36, 38, 40, 44, 46, 48, 50, 52, 54] {
        assert_eq!(
            episode(d.host(t * 1000, host(50, 90)), Available).opened_ms,
            active.opened_ms
        );
    }
    assert!(d.host(56_000, host(50, 90)).episode.is_none());
}

#[test]
fn a_second_signal_joins_and_outlives_the_first_without_renotifying() {
    let mut d = Detector::default();
    for t in [0, 2, 4, 6] {
        d.host(t * 1000, host(10, 90));
    }
    for t in [8, 10, 12] {
        d.host(t * 1000, host(10, 2));
    }
    let joined = d.host(14_000, host(10, 2)).episode.unwrap();
    assert_eq!(joined.opened_ms, Revision(6000));
    assert_eq!(joined.reasons.len(), 2);
    assert!(joined.critical);
    for t in [16, 18, 20, 22, 24, 26] {
        d.host(t * 1000, host(70, 2));
    }
    assert_eq!(
        episode(d.host(28_000, host(70, 2)), SwapFree).opened_ms,
        joined.opened_ms
    );
}

#[test]
fn some_and_full_use_intervals_not_a_lingering_average() {
    for (kind, per_second) in [(SomeStall, 110_000), (FullStall, 40_000)] {
        let mut d = Detector::default();
        let mut read = |sec, total| {
            let mut h = host(80, 80);
            let counter = Some(Stall {
                avg10_basis_points: 9000,
                total_us: Revision(total),
            });
            if kind == SomeStall {
                h.stalls.some = counter;
            } else {
                h.stalls.full = counter;
            }
            d.host(sec * 1000, h)
        };
        for t in [0, 2, 4, 6, 8] {
            assert!(
                read(t, if t == 0 { 0 } else { 1_000_000 })
                    .episode
                    .is_none()
            );
        }
        assert!(read(10, 0).unknown.contains(&kind));
        for t in [12, 14, 16] {
            assert!(read(t, (t - 10) * per_second).episode.is_none());
        }
        let alarm = episode(read(18, 8 * per_second), kind);
        assert_eq!(
            alarm.reasons[0].basis_points,
            Some((per_second / 100) as u16)
        );
        assert!(!alarm.critical);
    }
}

#[test]
fn tighter_ancestors_compare_their_own_charge_and_zero_swap_is_disabled() {
    let mut leaf = MemoryGroup {
        device: Revision(1),
        inode: Revision(2),
        current_bytes: Some(Revision(20)),
        high: Some(MemoryLimit::Max),
        max: Some(MemoryLimit::Bytes(Revision(1000))),
        swap_max: Some(MemoryLimit::Bytes(Revision(0))),
        swap_current_bytes: Some(Revision(0)),
        stalls: host(90, 90).stalls,
        high_events: None,
        oom_events: None,
        oom_kills: None,
    };
    let mut parent = MemoryGroup {
        inode: Revision(1),
        current_bytes: Some(Revision(93)),
        max: Some(MemoryLimit::Bytes(Revision(100))),
        ..leaf
    };
    let (mut a, mut b) = (Detector::default(), Detector::default());
    for t in [0, 2, 4, 6] {
        let safe = a.group(t * 1000, leaf);
        assert!(safe.episode.is_none() && safe.disabled.contains(&SwapMax));
        let read = b.group(t * 1000, parent);
        if t == 6 {
            assert_eq!(episode(read, Max).reasons[0].basis_points, Some(700));
        }
    }
    parent.current_bytes = None;
    assert_eq!(
        episode(b.group(8000, parent), Max).reasons[0].phase,
        PressurePhase::Unknown
    );
    leaf.high = Some(MemoryLimit::Bytes(Revision(18)));
    leaf.swap_max = Some(MemoryLimit::Bytes(Revision(100)));
    leaf.swap_current_bytes = Some(Revision(99));
    for t in [8, 10, 12] {
        a.group(t * 1000, leaf);
    }
    let joined = a.group(14_000, leaf).episode.unwrap();
    assert_eq!(
        joined.reasons.iter().map(|r| r.signal).collect::<Vec<_>>(),
        [High, SwapMax]
    );
    assert!(joined.critical);
}
