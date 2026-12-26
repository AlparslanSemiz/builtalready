"""The words of a failed model call that other modules act on. An adapter of a model CLI puts them
into its reason; everything else in a reason is only shown."""

CALLED_A_TOOL = "called a tool"  # a passing error: the same prompt usually works the second time
TIME_BOX = "time box used up"  # not asked again: a second try would double the wait
OFF_SCHEMA = "does not match the schema"  # the problems after it quote the model's own words
