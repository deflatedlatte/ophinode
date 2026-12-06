import unittest

from ophinode.builder import config

GROUPS = (
    config.ORCHESTRATION_CONFIG_KEYS,
    config.PRESERVE_CONFIG_KEYS,
    config.PAGE_BUILD_CONFIG_KEYS,
)

class ConfigKeyGroupsTest(unittest.TestCase):
    def test_groups_do_not_overlap(self):
        self.assertEqual(
            sum(len(group) for group in GROUPS), len(set().union(*GROUPS))
        )

    def test_every_key_has_a_default_and_every_default_a_key(self):
        defaults = {
            name
            for name, value in vars(config.DefaultConfig).items()
            if isinstance(value, staticmethod)
        }
        self.assertEqual(set().union(*GROUPS), defaults)

if __name__ == "__main__":
    unittest.main()
