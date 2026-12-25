"""A skill tree beside other skills is a total or an add as its own clause says ("max fire tree, 1 point in
teleport"), not as another clause does."""

from __future__ import annotations

import unittest
from unittest import mock

from localedit import engine

# no test data: the tests are skipped, also when this file is run alone
try:
    from localedit.tests.support import Sandbox
except unittest.SkipTest as e:
    Sandbox, NO_DATA = unittest.TestCase, str(e)
else:
    NO_DATA = ""

SORC = "Phasinghydravid"  # has fire skill points already


def tree(name: str, points: int, **more) -> dict:
    return {"do": "skills", "tree": {"tree": name, "points": points}, **more}


def skill(name: str, points: int, **more) -> dict:
    return {"do": "skills", "skills": [{"skill": name, "points": points}], **more}


@unittest.skipIf(NO_DATA, NO_DATA)
class TreeModeByClause(Sandbox):
    def ask(self, request: str, *commands: dict):
        from localedit.resolve import Resolver

        with mock.patch.object(engine.llm, "ask", return_value=(list(commands), {})):
            u = engine.understand(Resolver(self.mgr), request, SORC)
        self.assertIsNone(u.error)
        self.assertEqual(u.result.asks, [])
        return u

    def check(self, request: str, commands: list[dict], want: list[dict]) -> list:
        """The grounded commands are `want` whichever flag the model wrote; the plan's steps."""
        steps = []
        for flags in ({}, {"add": True}):
            with self.subTest(request, flags=flags):
                u = self.ask(request, *({**c, **flags} for c in commands))
                self.assertEqual(u.grounded, want)
                steps = u.result.steps
                self.assertEqual({s.op for s in steps}, {"set_skills"})
        return steps

    def test_the_plan_sets_the_tree_to_20(self):
        have = {s["id"]: s["points"] for s in self.char(SORC).skills_view()}
        fire, teleport = self.check(
            "max fire tree, 1 point in teleport",
            [tree("fire", 20), skill("teleport", 1)],
            [tree("fire", 20), skill("teleport", 1, add=True)],
        )
        self.assertTrue(any(have[int(k)] for k in fire.args["skills"]))
        self.assertGreater(len(fire.args["skills"]), 5)
        self.assertEqual(set(fire.args["skills"].values()), {20})
        ((sid, points),) = teleport.args["skills"].items()
        self.assertEqual(points, have[int(sid)] + 1)

    def test_each_clause_has_its_own_mode(self):
        for request, commands, want in (
            (
                "max fire tree and add 5 points to blizzard",
                [tree("fire", 20), skill("blizzard", 5)],
                [tree("fire", 20), skill("blizzard", 5, add=True)],
            ),
            (
                "max my fire skills and 1 point in every cold skill",
                [tree("fire skills", 20), tree("cold", 1)],
                [tree("fire skills", 20), tree("cold", 1, add=True)],
            ),
            (
                "set all fire skills to 20 and 5 points in every cold skill",
                [tree("fire", 20), tree("cold", 5)],
                [tree("fire", 20), tree("cold", 5, add=True)],
            ),
        ):
            self.check(request, commands, want)

    def test_a_tree_and_skills_in_one_command_are_split(self):
        both = {**tree("fire", 20), **skill("teleport", 1)}
        self.check(
            "max fire tree, 1 point in teleport",
            [both],
            [tree("fire", 20), skill("teleport", 1, add=True)],
        )

    def test_unchanged(self):
        for request, commands, want in (
            (
                "max fire tree and max cold tree",
                [tree("fire", 20), tree("cold", 20)],
                [tree("fire", 20), tree("cold", 20)],
            ),
            ("max fire tree", [tree("fire", 20)], [tree("fire", 20)]),
            (
                "1 point in every cold skill",
                [tree("cold", 1)],
                [tree("cold", 1, add=True)],
            ),
            (
                "20 points in every fire skill and 1 point in every cold skill",
                [tree("fire", 20), tree("cold", 1)],
                [tree("fire", 20, add=True), tree("cold", 1, add=True)],
            ),
            (
                "max hydra and put 1 point in teleport",
                [skill("hydra", 20), skill("teleport", 1)],
                [skill("hydra", 20), skill("teleport", 1, add=True)],
            ),
        ):
            self.check(request, commands, want)


if __name__ == "__main__":
    unittest.main()
