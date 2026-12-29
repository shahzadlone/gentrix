use gentrix_protocol::*;

#[test]
fn canonical_control_examples() {
    let fixture=br#"{"callId":"18446744073709551615","action":{"grant":{"view":"0000000000000000000000000000001f","right":"write","expected":"0"}}}"#;
    let req = decode::<Request>(fixture).unwrap();
    assert_eq!(req.call_id, Revision(u64::MAX));
    assert_eq!(req.call_id.next(), Err(Refusal::Exhausted));
    assert_eq!(serde_json::to_vec(&req).unwrap(), fixture);
    for invalid in [
        r#"{"callId":"0","callId":"1","action":{"list":{}}}"#,
        r#"{"callId":"0","action":{"list":{"actor":"root"}}}"#,
        r#"{"callId":"0","action":{"list":{},"list":{}}}"#,
        r#"{"callId":"0","action":{"wait":{"millis":3,"millis":4}}}"#,
        r#"{"callId":"1","action":{"detach":{"view":"00000000000000000000000000000000"}}}"#,
        r#"{"callId":1,"action":{"list":{}}}"#,
        r#"{"callId":"00","action":{"list":{}}}"#,
        r#"{"callId":"+1","action":{"list":{}}}"#,
        r#"{"callId":"18446744073709551616","action":{"list":{}}}"#,
        r#"{"callId":"2","action":{"new_unknown_method":{}}}"#,
    ] {
        assert_eq!(
            decode::<Request>(invalid.as_bytes()),
            Err(Refusal::Invalid),
            "{invalid}"
        );
    }
    assert_eq!(decode::<Request>(b"{\xff}"), Err(Refusal::Invalid));
}
#[test]
fn framing_is_bounded_before_allocation() {
    for n in [
        0,
        1,
        CONTROL_MAX - 1,
        CONTROL_MAX,
        CONTROL_MAX + 1,
        u32::MAX as usize,
    ] {
        assert_eq!(
            length((n as u32).to_be_bytes(), CONTROL_MAX).is_ok(),
            (1..=CONTROL_MAX).contains(&n)
        );
    }
    for n in [31, 32, 33] {
        let s = format!("{}0{}", r#"{"v":"#.repeat(n), "}".repeat(n));
        assert_eq!(decode::<serde_json::Value>(s.as_bytes()).is_ok(), n <= 32);
    }
}
#[test]
fn key_records_are_bounded_and_distinct_from_raw_input() {
    for bad in [
        b"\x01\0\0".as_slice(),
        b"\x01\0\0\0",
        b"\x04\0\0a",
        b"\x01\x08\0a",
        b"\x01\0\0a\x1b",
        b"\x01\0\0a\xff",
        b"\x03\0\0aa",
        b"\x01\0\xff\xff",
    ] {
        assert!(KeyEvent::parse(bad).is_err());
    }
    let mut packed = b"\x01\x03\0a".to_vec();
    packed.extend_from_slice("é".repeat(32).as_bytes());
    let key = KeyEvent::parse(&packed).unwrap();
    assert_eq!(
        (key.action, key.mods, key.code, key.text.len()),
        (1, 3, 97, 64)
    );
    packed.push(b'a');
    assert!(KeyEvent::parse(&packed).is_err());
}

#[test]
fn mouse_records_distinguish_motion_wheels_and_buttons() {
    let mut packed = [0; MouseEvent::LEN];
    packed[..8].copy_from_slice(&400_u64.to_be_bytes());
    packed[8..].copy_from_slice(&[3, 0, 7, 1, 2, 0, 5, 255, 9]);
    let m = MouseEvent::parse(&packed).unwrap();
    assert_eq!((m.epoch.0, m.col, m.row, m.x, m.y), (400, 258, 5, 255, 9));
    assert!(MouseEvent::parse(&packed[..MouseEvent::LEN - 1]).is_err());
    for (action, button, mods) in [(1, 0, 0), (0, 1, 0), (2, 4, 0), (3, 7, 0), (1, 1, 8)] {
        packed[8..11].copy_from_slice(&[action, button, mods]);
        assert!(MouseEvent::parse(&packed).is_err());
    }
}

#[test]
fn image_extents_reject_overflow_bad_crops_and_oversized_aggregate_before_body_reads() {
    let mut scene = ImageScene {
        cell: CellPixels {
            width: 8,
            height: 16,
        },
        sources: vec![Raster {
            width: 1024,
            height: 512,
            channels: 4,
            pixels: Default::default(),
        }],
        placements: vec![ImagePlacement {
            source: 0,
            x: -16,
            y: -16,
            w: 256,
            h: 128,
            sx: 0,
            sy: 3,
            sw: 1024,
            sh: 509,
            layer: 1,
        }],
    };
    assert_eq!(scene.validate(), Ok(IMAGE_BYTES));
    let p = scene.placements[0];
    for bad in [
        ImagePlacement { sx: 1, ..p },
        ImagePlacement { sy: u32::MAX, ..p },
        ImagePlacement { source: 1, ..p },
        ImagePlacement { w: 0, ..p },
        ImagePlacement { sw: u32::MAX, ..p },
        ImagePlacement { x: i32::MIN, ..p },
        ImagePlacement { layer: 3, ..p },
    ] {
        scene.placements[0] = bad;
        assert_eq!(scene.validate(), Err(Refusal::Invalid));
    }
    scene.placements[0] = p;
    scene.placements.push(ImagePlacement { source: 1, ..p });
    scene.sources.push(scene.sources[0].clone());
    assert_eq!(scene.validate(), Err(Refusal::Exhausted));
    scene.sources[0].channels = 1;
    assert_eq!(scene.validate(), Err(Refusal::Invalid));
}

#[test]
fn link_inspection_excludes_controls_and_truncated_destinations() {
    let boundary = format!("https://{}", "a".repeat(LINK_MAX - 8));
    assert!(inspectable_uri(&boundary));
    assert!(!inspectable_uri(&(boundary + "x")));
    assert!(inspectable_uri("custom+scheme:x%0Ay"));
    for uri in [
        "1:a",
        ":part",
        "file:",
        "text",
        "https://x\0",
        "https://x\ry",
        "https://x y",
        "urn:\u{202e}abc",
    ] {
        assert!(!inspectable_uri(uri));
    }
}

#[test]
fn viewport_limits_and_utf16_boundaries() {
    let size = Size { cols: 80, rows: 24 };
    let style = Paint {
        start: 2,
        len: 1,
        fg: 0xfefefe,
        bg: DEFAULT_COLOR,
        flags: 3,
    };
    let row = encode_row(0, false, "𐐀x", [style].into_iter(), std::iter::empty()).unwrap();
    let (_, decoded) = decode_row(&row, size, Revision(0), false).unwrap();
    assert_eq!(decoded.runs, [style]);
    for n in 0..row.len() {
        assert!(decode_row(&row[..n], size, Revision(0), false).is_err());
    }
    for invalid in [
        Paint { start: 1, ..style },
        Paint {
            len: u32::MAX,
            ..style
        },
        Paint {
            flags: 128,
            ..style
        },
        Paint {
            fg: 0x1000000,
            ..style
        },
    ] {
        let bad = encode_row(0, false, "𐐀x", [invalid].into_iter(), std::iter::empty()).unwrap();
        assert!(decode_row(&bad, size, Revision(0), false).is_err());
    }
    let span = CellSpan(0, 1, 2);
    let mapped = encode_row(0, false, "𐐀x", [style].into_iter(), [span].into_iter()).unwrap();
    assert!(decode_row(&mapped, size, Revision(0), false).is_err());
    assert!(decode_row(&row, size, Revision(0), true).is_err());
    assert_eq!(
        decode_row(&mapped, size, Revision(0), true)
            .unwrap()
            .1
            .spans
            .unwrap(),
        [span]
    );
    for bad in [
        CellSpan(0, 2, 1),
        CellSpan(1, 1, 2),
        CellSpan(0, 3, 2),
        CellSpan(0, 2, 0),
        CellSpan(0, 2, u32::MAX),
        CellSpan(79, 2, 2),
    ] {
        assert_eq!(validate_spans("𐐀x", 80, &[bad]), Err(Refusal::Invalid));
    }
    assert_eq!(
        validate_spans("界é", 3, &[CellSpan(0, 2, 1), CellSpan(1, 1, 2)]),
        Err(Refusal::Invalid)
    );
    validate_spans("界é", 3, &[CellSpan(0, 2, 1), CellSpan(2, 1, 2)]).unwrap();
    let mut packet = Viewport {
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
        base: Some(Revision(3)),
        frame: Revision(4),
        parsed: Revision(10),
        geometry: Revision(0),
        size,
        modes: DisplayModes {
            application_cursor: false,
            bracketed_paste: false,
            alternate: false,
            cursor_shape: 1,
        },
        title: None,
        mouse: None,
        canonical_echo: false,
        images: None,
        cursor: None,
        finished: false,
        mapped: false,
        packets: vec![],
        lengths: Vec::new(),
    };
    packet.title = Some("界".repeat(85) + "a");
    packet.validate().unwrap();
    for bad in [
        "界".repeat(86),
        "test\u{202e}dir".into(),
        "hidden\nline".into(),
    ] {
        packet.title = Some(bad);
        assert_eq!(packet.validate(), Err(Refusal::Invalid));
    }
    packet.title = None;
    for n in [0, 8, 9, ROW_MAX - 1, ROW_MAX, ROW_MAX + 1] {
        packet.lengths = vec![n as u32];
        assert_eq!(packet.validate().is_ok(), (9..=ROW_MAX).contains(&n));
    }
    packet.lengths = vec![ROW_MAX as u32; 8];
    packet.validate().unwrap();
    packet.lengths[0] -= 8;
    packet.lengths.push(9);
    assert_eq!(packet.validate(), Err(Refusal::Exhausted));
    packet.lengths[0] -= 2;
    packet.validate().unwrap();
    packet.base = None;
    assert_eq!(packet.validate(), Err(Refusal::Invalid));
}

#[test]
fn paint_cannot_split_surrogates_overlap_or_escape_the_held_text() {
    let glyph = Paint {
        start: 1,
        len: 2,
        fg: 0x123456,
        bg: DEFAULT_COLOR,
        flags: 127,
    };
    let following = Paint {
        start: 3,
        len: 2,
        ..glyph
    };
    let text = "a𐐀é";
    validate_paints(text, &[glyph, following]).unwrap();
    for bad in [
        Paint { len: 0, ..glyph },
        Paint { len: 1, ..glyph },
        Paint { start: 2, ..glyph },
        Paint {
            len: u32::MAX,
            ..glyph
        },
        Paint {
            start: u32::MAX,
            ..glyph
        },
        Paint {
            fg: 0x1000000,
            ..glyph
        },
        Paint {
            bg: 0xff000000,
            ..glyph
        },
        Paint {
            flags: 128,
            ..glyph
        },
    ] {
        assert_eq!(validate_paints(text, &[bad]), Err(Refusal::Invalid));
    }
    assert_eq!(
        validate_paints(text, &[glyph, glyph]),
        Err(Refusal::Invalid)
    );
    assert_eq!(
        validate_paints(text, &[following, glyph]),
        Err(Refusal::Invalid)
    );
    let mut runs: Vec<_> = (0..512)
        .map(|start| Paint {
            start,
            len: 1,
            ..glyph
        })
        .collect();
    let long = "x".repeat(513);
    validate_paints(&long, &runs).unwrap();
    runs.push(Paint {
        start: 512,
        len: 1,
        ..glyph
    });
    assert_eq!(validate_paints(&long, &runs), Err(Refusal::Invalid));
}

#[test]
fn refuse_required_extensions_and_ignore_optional_ones() {
    let msg=br#"{"min":1,"max":2,"platform":"linux","role":"client","required":["view"],"optional":["future"],"limits":{"control":4096,"input":16,"outstanding":4}}"#;
    let instance = Instance {
        boot: BootId::new(2).unwrap(),
        keeper: KeeperId::new(1).unwrap(),
    };
    let negotiate = |methods: &[&str]| {
        decode::<Hello>(msg).unwrap().negotiate(
            Role::Client,
            |name| methods.contains(&name),
            instance,
            ConnectionId::new(3).unwrap(),
        )
    };
    assert_eq!(negotiate(&[]), Err(Refusal::Unsupported));
    let w = negotiate(&["view"]).unwrap();
    assert_eq!(w.capabilities, ["view"]);
    assert_eq!(
        w.limits,
        Limits {
            control: 4096,
            input: 16,
            outstanding: 1
        }
    );
    assert_eq!(w.version, 1);
}
