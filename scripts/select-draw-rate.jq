# Read the four results from the two paired checkpoints with jq -s.
def pair($name):
  map(select(.pair == $name)) | sort_by(.independent_draw_rate)
  | if map(.independent_draw_rate) == [0.5, 1] and all(.[]; .outcome == "completed")
       and .[0].start_generation == .[1].start_generation then {half: .[0], full: .[1]}
    else null end;
def pool:
  {new_full: (map(.new_full) | add), seconds: (map(.seconds) | add)}
  | . + {full_per_hour: (3600 * .new_full / .seconds)};

[pair("A"), pair("B")] as $pairs
| if any($pairs[]; . == null) or $pairs[1].full.start_generation <= $pairs[0].full.start_generation then
    {independent_draw_rate: 1, reason: "incomplete_pair"}
  else
    ([$pairs[].full] | pool) as $full | ([$pairs[].half] | pool) as $half
    | {full_rate: $full, half_rate: $half}
      + (if any($pairs[]; .half.new_full * .full.seconds <= .full.new_full * .half.seconds) then
           {independent_draw_rate: 1, reason: "half_did_not_win_both_pairs"}
         elif 10 * $half.new_full * $full.seconds < 11 * $full.new_full * $half.seconds then
           {independent_draw_rate: 1, reason: "pooled_gain_below_10_percent"}
         else {independent_draw_rate: 0.5, reason: "two_wins_and_pooled_gain"} end)
  end
