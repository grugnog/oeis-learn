"""Generated diagnostics only. No catalog credit."""

import json
import os

import run as probe
from freeze import n, save
from run import GUEST, checked, length, pack, rewrite

A = "five:ctrl+range+rse+copy+sink+tail+cancel+factor|terms"
E = A + "|egg"
X = "$index"
p = "(param.get p0)"
q1 = "(param.get p1)"
u = "(param.get p2)"
z = "(int 0)"
o = "(int 1)"
b = "(get $b0)"
c = "(get $c0)"
B = "(local $b0 bigint) "
C = "(local $c0 control) "
L = B + C


def program(result, body=""):
    return "(program " + body + "(return " + result + "))"


def cast(x):
    return f"(to_bigint (to_control {x}))"


def accumulator(update, extra=""):
    return program(
        b,
        B
        + "(local $b1 bigint) "
        + C
        + "(loop $c0 (to_control $index) "
        + extra
        + "(set $b0 "
        + update
        + ")) ",
    )


indices = list(map(str, [-3, -1, 0, 1, 2, 3, 7, 12]))


def case(name, src, arm=A, values=(), want=None, keep=None, exclude=None):
    a = {"id": name, "raw": src, "assignment": list(values)}
    assert n.program_bits(src, list(values)) > 0
    r = checked(a, arm)
    left = pack(src, values)
    right = pack(r["s"], tuple(r["b"]))
    compare = json.loads(n.compare_frozen(left, right, GUEST, indices))
    assert rewrite.valid_comparison(compare, indices)
    assert compare["disposition"] not in ("inconclusive", "rejected"), (name, compare)
    if want is not None:
        assert r["s"] == want, (name, r, want)
    if keep is not None:
        assert keep in r["s"], (name, r)
    if exclude is not None:
        assert exclude not in r["s"], (name, r)
    print(name, length(src), length(r["s"]), r["mapping"], r["s"])
    results.append(
        dict(
            name=name,
            source=src,
            values=values,
            arm=arm,
            old=length(src),
            new=length(r["s"]),
            check=compare,
            **r,
        )
    )
    return r


if __name__ == "__main__":
    results = []
    case(
        "sum-diff",
        program(f"(sub (add {p} {q1}) (add {p} {u}))"),
        "base:egg",
        ("5", "4", "2"),
        want=program(f"(sub {p} {q1})"),
    )
    twist = program(f"(sub (add (add {p} {q1}) $index) (add {p} {u}))")
    for rule in ["cancel+factor", "egg", "terms"]:
        case("nested-" + rule, twist, "base:" + rule, ("5", "4", "2"))
    case(
        "range-cast",
        program("(to_bigint (to_control (add (to_bigint (control 1)) (to_bigint (control 1)))))"),
        "base:egg",
        exclude="to_control",
    )
    case("unproven", program(cast(X)), "base:egg", want=program(cast(X)))
    case("eager", program(f"(select (true) {X} {cast(X)})"), keep="to_control")
    case(
        "lazy", program(X, B + f"(if (false) (then (set $b0 {cast(X)})) (else )) "), want=program(X)
    )
    case(
        "empty-fails",
        program(X, "(if (control.lt (to_control $index) (control 0)) (then ) (else )) "),
        keep="to_control",
    )
    case(
        "zero-reset",
        program(
            "(to_bigint (get $c0))",
            C
            + "(local $c1 control) (set $c0 (control 1)) (loop $c0 (control 0) (set $c1 (to_control $index))) ",
        ),
        exclude="to_control",
    )
    case(
        "exit",
        program(
            "(to_bigint (get $c0))", C + "(set $c0 (control 1)) (loop $c0 (increment (get $c0)) ) "
        ),
        "empty-loop",
        keep="(set $c0 (increment (get $c0)))",
    )
    case("bounds", program(X, C + "(loop $c0 (to_control $index) ) "), keep="to_control")
    case(
        "overflow",
        program("(to_bigint (increment (to_control (param.get p0))))"),
        E,
        ("2147483647",),
        keep="increment",
    )
    case(
        "accumulator",
        accumulator(f"(sub (add {b} {o}) (sub {o} {X}))", "(set $b1 $index) "),
        E,
        keep="(loop",
        exclude="(set $b1",
    )
    acc = accumulator(f"(sub (add {b} {X}) (add {X} (int 1)))")
    for rule in ["cancel", "egg"]:
        case("update-" + rule, acc, "base:" + rule, keep="(sub (get $b0) (int 1))")
    case(
        "versions",
        program(
            "(sub (get $b0) (get $b1))",
            B + "(local $b1 bigint) (set $b0 $index) (set $b1 (get $b0)) (set $b0 (int 1)) ",
        ),
        E,
    )
    case(
        "different-paths",
        program(
            b, B + "(if (lt $index (int 1)) (then (set $b0 $index)) (else (set $b0 (int 1)))) "
        ),
        E,
        keep="(if ",
    )
    case(
        "common-tail",
        program(b, B + "(if (lt $index (int 1)) (then (set $b0 $index)) (else (set $b0 $index))) "),
        "base:tail",
        keep="(set $b0 $index)",
    )
    for fit in [("5", "5"), ("5", "6")]:
        r = case("distinct-" + fit[1], program(f"(sub {p} {q1})"), "base:egg", fit)
        assert r["mapping"] == [0, 1]
    for value in ["1", "-1", "2147483648"]:
        r = case("refit-" + value, program(f"(mul (to_bigint (control 0)) {cast(p)})"), E, (value,))
        assert r["mapping"] == ([] if value == "1" else [0])
    for i, term in enumerate(
        [
            "(mul $index $index)",
            "(mul (add $index $index) (mul (add $index (int 1)) (add $index $index)))",
        ]
    ):
        no = program(f"(add {term} {term})")
        withlocal = program(f"(add {b} {b})", B + f"(set $b0 {term}) ")
        case("inline-" + str(i), no, "base:egg")
        case("share-" + str(i), withlocal, "base:egg")
        cmp = json.loads(n.compare_frozen(pack(no, ()), pack(withlocal, ()), GUEST, indices))
        assert cmp["numeric"] == len(indices)
    probe.proc.terminate()
    probe.proc.wait()
    probe.proc = None
    os.environ["PROBE_NODES"] = "1"
    r = case("forced-budget", twist, "base:egg", ("5", "4", "2"))
    assert (
        r["trace"] == ["budget"]
        and r["s"] == json.loads(n.normalize(twist, assignment=["5", "4", "2"]))["structure"]
    )
    save(results, "stress.jsonl")
