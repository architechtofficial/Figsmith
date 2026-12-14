"""False-positive and catch tests for the static gate (check.py).

    python -m unittest tests/verify/test_check.py
Playwright is not needed: the tests only pass source text through the gate.
"""
import unittest

from core.verify import check

CONTRACT = check.load_contract(check.DEFAULT_PACK)
SHELL = check.shell_components(check.TEMPLATE)

SKELETON = """function Screen() {
  const accounts = [{ name: 'Checking', icon: 'account_balance' }];
  return (
    <Container maxWidth="lg" sx={{ pb: 3 }}>
      <Box sx={{ maxWidth: 800, mx: 'auto' }}>
        %s
      </Box>
    </Container>
  );
}
"""


def errors_of(body: str) -> list[str]:
    return [f.message for f in check.check(SKELETON % body, CONTRACT, SHELL)
            if f.severity == "error"]


class FalsePositives(unittest.TestCase):
    def test_valid_icon_name(self):
        # The skeleton itself carries `icon: 'account_balance'`.
        self.assertEqual(errors_of("<Typography>Hello</Typography>"), [])

    def test_template_literal(self):
        self.assertEqual(errors_of("<Typography key={`row-${1}`}>Hello</Typography>"), [])

    def test_image_border_radius(self):
        self.assertEqual(errors_of(
            "<Box component=\"img\" src=\"images/g1.png\" alt=\"x\" "
            "sx={{ display: 'block', borderRadius: 1 }} />"), [])
        self.assertEqual(errors_of(
            "<CardMedia component=\"img\" image=\"g.png\" alt=\"x\" "
            "sx={{ borderRadius: 1 }} />"), [])

    def test_border_radius_on_another_element_is_caught(self):
        # The exception belongs to the image tag; it does not leak to the Box next to it.
        out = errors_of("<Box component=\"img\" src=\"a.png\" alt=\"x\" />\n"
                        "        <Box sx={{ borderRadius: 2 }}>x</Box>")
        self.assertTrue(any("borderRadius" in m for m in out), out)

    def test_react_fragment(self):
        self.assertEqual(errors_of(
            "{[1,2].map(i => <React.Fragment key={i}><Typography>a</Typography>"
            "</React.Fragment>)}"), [])
        self.assertEqual(errors_of(
            "{[1,2].map(i => <Fragment key={i}><Typography>a</Typography></Fragment>)}"), [])

    def test_regex_anchor_is_not_a_symbol(self):
        # From real screens: the `$` inside `/^(\d)(\d)\1\2$/` is an anchor.
        self.assertEqual(errors_of("{/^(\\d)(\\d)\\1\\2$/.test('x') && <Typography>a</Typography>}"), [])

    def test_phone_number_is_not_a_colour(self):
        self.assertEqual(errors_of("<Typography>05321234567</Typography>"), [])

    def test_ticket_number_is_not_a_colour(self):
        self.assertEqual(errors_of("<Typography>Ticket #1234</Typography>"), [])


class StillCaught(unittest.TestCase):
    def assertCatches(self, body: str, part: str):
        out = errors_of(body)
        self.assertTrue(any(part in m for m in out), out)

    def test_hex_in_sx(self):
        self.assertCatches("<Typography sx={{ color: '#ff0000' }}>a</Typography>", "hard-coded colour")

    def test_hex_in_style(self):
        self.assertCatches("<Box style={{ background: '#fff' }}>a</Box>", "hard-coded colour")

    def test_quoted_hex_data(self):
        self.assertCatches("<Box>{['#ff0000', '#00ff00'].length}</Box>", "hard-coded colour")

    def test_icons_material(self):
        self.assertCatches("<Typography>@mui/icons-material</Typography>", "icon family")

    def test_invented_component(self):
        self.assertCatches("<SuperCard>x</SuperCard>", "<SuperCard> is not in the design system")

    def test_invented_icon_name(self):
        out = [f.message for f in check.check(
            SKELETON.replace("account_balance", "no_such_icon_name") % "<Typography>a</Typography>",
            CONTRACT, SHELL) if f.severity == "error"]
        self.assertTrue(any("no_such_icon_name" in m for m in out), out)


class NoCatastrophicBacktracking(unittest.TestCase):
    def test_unclosed_grid_with_many_line_breaks(self):
        # Was `(?:[^>]|\n)*?`: exponential on this input (CodeQL py/redos).
        import time
        began = time.monotonic()
        check._GRID_OPEN_RE.findall("<Grid" + "\n" * 50_000)
        self.assertLess(time.monotonic() - began, 1.0)

    def test_grid_open_still_matches(self):
        self.assertEqual(check._GRID_OPEN_RE.findall('<Grid item md={4}>'), [(" item md={4}", "")])
        self.assertEqual(check._GRID_OPEN_RE.findall('<Grid\n  item\n  md={6} />'),
                         [("\n  item\n  md={6} ", "/")])


if __name__ == "__main__":
    unittest.main()
