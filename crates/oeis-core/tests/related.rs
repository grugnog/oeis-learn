//! Structural matches explain a computation. They are never executable evidence.
use oeis_core::donors::features;
use oeis_core::related::{Location, RelatedIndex};

const LOOP: &str = "(program (local $x bigint) (local $y bigint) (local $i control)     (set $x (int 1)) (loop $i (to_control $index)     (set $x (add (get $x) (int 3))) (set $y (mul (get $x) (int 3)))) (return (get $y)))";

#[test]
fn preserve_typed_roles_repeated_holes_and_locations() {
    let baseline = features(LOOP).unwrap();
    let changed_names = LOOP.replace("$x", "$acc").replace("$y", "$value");
    assert_eq!(baseline, features(&changed_names).unwrap());
    let different = features(&LOOP.replace("(int 3)", "(int 9)")).unwrap();
    assert_ne!(baseline, different);
    let abstracted = |s: &str| {
        features(s)
            .unwrap()
            .into_keys()
            .filter(|f| f.view == "abstract")
            .collect::<Vec<_>>()
    };
    assert_eq!(
        abstracted(LOOP),
        abstracted(&LOOP.replace("(int 3)", "(int 9)"))
    );
    assert_ne!(
        abstracted(LOOP),
        abstracted(&LOOP.replacen("(int 3)", "(int 9)", 1))
    );
    assert_ne!(
        abstracted(LOOP),
        abstracted(&LOOP.replace("(to_control $index)", "(control 1)"))
    );
    assert!(baseline.values().all(|locations| !locations.is_empty()));
    assert!(features("(program (return (control 1)))").is_err());
}

fn location(entry: &str, program: &str, binding: &str) -> Location {
    (entry.into(), program.into(), binding.into())
}

#[test]
fn distinguish_context_dependencies_and_nested_control() {
    let context = LOOP
        .replace("(int 1)", "(int 5)")
        .replace("(return (get $y))", "(return $index)");
    let dependency = LOOP.replace("(mul (get $x)", "(mul (get $y)");
    let nested = LOOP.replace(
        "(set $y (mul (get $x) (int 3)))",
        "(if (true) (then (set $y (mul (get $x) (int 3)))) (else))",
    );
    let index = RelatedIndex::build(
        1,
        "root".into(),
        vec![
            location("A000001", &context, "a"),
            location("A000002", &dependency, "b"),
            location("A000003", &nested, "c"),
        ],
    )
    .unwrap();
    let score = index.compare(LOOP, &context).unwrap();
    assert_eq!(score.body, 1.0);
    assert_eq!(score.updates, 1.0);
    assert!(score.weighted > 0.0 && score.weighted < 1.0);
    let changed = index.compare(LOOP, &dependency).unwrap();
    assert_eq!(changed.body, 0.0);
    assert!(changed.updates < 1.0 && changed.weighted < score.weighted);
    assert_eq!(index.compare(LOOP, &nested).unwrap().body, 0.0);
    for (source, field) in [
        (&context, "initialization"),
        (&context, "return"),
        (&dependency, "dependency"),
        (&nested, "control"),
    ] {
        let explanation = index.explain(LOOP, source).unwrap();
        assert!(explanation["differences"]
            .as_array()
            .unwrap()
            .iter()
            .any(|w| w["key"]["field"] == field));
        assert!(explanation["shared"]
            .as_array()
            .unwrap()
            .iter()
            .any(|w| w["key"]["field"] == "update"));
    }
}

#[test]
fn exact_keys_distinguish_colliding_addresses_and_withdrawn_membership() {
    // Deliberately use the same location token on distinct entries.
    let identity = "(program (return $index))";
    let zero = "(program (return (int 0)))";
    let mut rows = vec![
        location("A000002", identity, "same"),
        location("A000001", identity, "same"),
        location("A000001", identity, "other"),
        location("A000001", zero, "different"),
    ];
    let index = RelatedIndex::build(5, "one".into(), rows.clone()).unwrap();
    assert_eq!(index.locations().len(), 4);
    for feature in features(identity).unwrap().keys() {
        assert_eq!(index.frequency(feature), 2);
        assert_eq!(index.lookup(feature).count(), 3);
    }
    assert!(index.compare(identity, zero).unwrap().weighted < 1.0);
    rows.remove(0);
    let new = RelatedIndex::build(6, "two".into(), rows).unwrap();
    assert!(new.require(5, "one").is_err());
    assert!(new.require(6, "one").is_err());
    assert!(new.require(6, "two").is_ok());
    assert_eq!(new.locations().len(), 3);
    for feature in features(identity).unwrap().keys() {
        assert_eq!(new.frequency(feature), 1);
    }
}

#[test]
fn nested_counter_is_defined_even_when_the_body_never_runs() {
    for bound in [0, 1] {
        let query = format!(
            "(program (local $x bigint) (local $i control) (local $j control) \
             (loop $i (to_control $index) (loop $j (control {bound}) (set $x (int 1))) \
             (set $x (add (get $x) (to_bigint (get $j))))) (return (get $x)))"
        );
        let renamed = query.replace("$j", "$counter");
        // This branch initializes j on the first outer trip only. Later
        // trips read the counter carried from the previous iteration.
        let carried = query
            .replace(
                "(loop $j",
                "(if (lt (to_bigint (get $i)) (int 1)) (then (loop $j",
            )
            .replace("(int 1)))", "(int 1)))) (else))");
        let index = RelatedIndex::build(
            1,
            "root".into(),
            vec![
                location("A000001", &renamed, "a"),
                location("A000002", &carried, "b"),
            ],
        )
        .unwrap();
        assert_eq!(index.compare(&query, &renamed).unwrap().weighted, 1.);
        assert!(index.compare(&query, &carried).unwrap().weighted < 1.);
        let report = index.explain(&query, &carried).unwrap();
        let has = |kind: &str, value: &str| {
            report[kind]
                .as_array()
                .unwrap()
                .iter()
                .any(|row| row["key"]["value"] == value)
        };
        assert!(has("differences", "local@1 ctrl1 -> big0"));
        assert!(has("differences", "carried@1 ctrl1 -> big0"));
        assert!(has("shared", "carried@1 big0 -> big0"));
    }
}
