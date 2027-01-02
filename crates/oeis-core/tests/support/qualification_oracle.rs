//! Fresh guest for each binding and source. Never consult match ranges or shared pages.
use oeis_core::{language::parse, lowering::lower, runtime::Runtime, GUEST};

pub fn ordered(structure: &str, terms: &[(i32, i32)]) -> (usize, Option<String>) {
    let exe = lower(&parse(structure, false).unwrap()).unwrap();
    let mut runtime = Runtime::new(GUEST).unwrap();
    let owner = runtime.owner(structure, &[], &exe).unwrap();
    for (ordinal, (i, v)) in terms.iter().enumerate() {
        let result = owner.execute(&i.to_string());
        if result.outcome != "value" || result.value != Some(v.to_string()) {
            return (ordinal, Some(result.outcome));
        }
    }
    (terms.len(), None)
}
