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
fn refuse_required_extensions_and_ignore_optional_ones() {
    let msg=br#"{"min":1,"max":2,"platform":"linux","role":"client","required":["view"],"optional":["future"],"limits":{"control":4096,"input":16,"outstanding":4}}"#;
    let instance = Instance {
        boot: BootId::new(2).unwrap(),
        keeper: KeeperId::new(1).unwrap(),
    };
    let negotiate = |methods: &[&str]| {
        decode::<Hello>(msg).unwrap().negotiate(
            Role::Client,
            methods,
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
