"""The action-pin check's contract: what counts as a pin that holds.

The check exists because a `uses:` line is two things — a commit and a claim about
which release that commit is — and nothing else compares them. These tests feed it
claims and tag maps, so the rule is pinned without touching the network.
"""

from __future__ import annotations

from pathlib import Path

from tools.action_pins import ActionPins

WORKFLOW = Path(".github/workflows/ci.yml")


def use(ref: str, comment: str = "", repo: str = "actions/checkout") -> ActionPins.Use:
    return ActionPins.Use(file=WORKFLOW, line=1, repo=repo, ref=ref, comment=comment)


SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"
OTHER = "11d5960a326750d5838078e36cf38b85af677262"


def test_a_true_version_comment_holds() -> None:
    tags = ActionPins.Tags({SHA: frozenset({"v7", "v7.0.1"})})
    assert ActionPins.check_use(use(SHA, "v7.0.1"), tags) == []


def test_a_version_comment_on_the_wrong_commit_fails() -> None:
    tags = ActionPins.Tags({SHA: frozenset({"v7.0.1"}), OTHER: frozenset({"v4.4.0"})})
    details = ActionPins.check_use(use(SHA, "v4.4.0"), tags)
    assert len(details) == 1
    assert "comment says v4.4.0" in details[0]
    assert "v7.0.1" in details[0]


def test_a_missing_version_comment_fails_and_names_the_real_tag() -> None:
    tags = ActionPins.Tags({SHA: frozenset({"v7.0.1"})})
    details = ActionPins.check_use(use(SHA, "pin a real release SHA"), tags)
    assert len(details) == 1
    assert "no version comment" in details[0]
    assert "v7.0.1" in details[0]


def test_an_untagged_claim_is_allowed_when_it_is_true() -> None:
    tags = ActionPins.Tags({OTHER: frozenset({"v4.4.0"})})
    assert ActionPins.check_use(use(SHA, "untagged: no release carries this commit"), tags) == []


def test_an_untagged_claim_is_rejected_when_a_tag_exists() -> None:
    tags = ActionPins.Tags({SHA: frozenset({"v7.0.1"})})
    details = ActionPins.check_use(use(SHA, "untagged: no release carries this commit"), tags)
    assert len(details) == 1
    assert "but it is v7.0.1" in details[0]


def test_a_tag_or_branch_ref_is_not_a_pin() -> None:
    details = ActionPins.check_use(use("v4", "v4"), ActionPins.Tags({SHA: frozenset({"v4.4.0"})}))
    assert len(details) == 1
    assert "not a commit SHA" in details[0]


def test_unreadable_tags_fail_rather_than_pass() -> None:
    details = ActionPins.check_use(use(SHA, "v7.0.1"), None)
    assert len(details) == 1
    assert "could not read tags" in details[0]


def test_the_comment_is_parsed_from_the_line() -> None:
    text = (
        "steps:\n"
        "  - uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4.4.0\n"
        "  - uses: docker://ghcr.io/ashbywinch/pr-agent:github_action\n"
        "  - uses: ./.github/actions/local\n"
    )
    uses = ActionPins.uses_in(text, WORKFLOW)
    assert len(uses) == 1
    assert uses[0].repo == "actions/checkout"
    assert uses[0].comment == "v4.4.0"
    assert uses[0].line == 2


def test_the_version_comment_tolerates_trailing_prose() -> None:
    tags = ActionPins.Tags({SHA: frozenset({"v2.9.4"})})
    comment = "v2.9.4 (latest v2; bare v2 tag deleted upstream)"
    assert ActionPins.check_use(use(SHA, comment, repo="marocchino/sticky-pull-request-comment"), tags) == []
