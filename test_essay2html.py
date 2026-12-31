#!/usr/bin/env python3
"""Tests for essay2html. Zero dependencies: python3 test_essay2html.py

Every test under "regressions" corresponds to a bug that shipped once.
"""
from collections import Counter
from contextlib import redirect_stderr
import html
from html.parser import HTMLParser
import io
from pathlib import Path
import random


import re
import subprocess
import sys
import unittest

from essay2html import EQUATIONS, after_front_matter, build, esc, inline, render, split_cells


def md(s):
    """Inline markdown → HTML, the way render() calls it."""
    return inline(esc(s))


def body(s):
    return render(s)[2]


class Inline(unittest.TestCase):
    def test_bold(self):
        self.assertEqual(md("a **bold** b"), "a <strong>bold</strong> b")

    def test_italic(self):
        self.assertEqual(md("a *soft* b"), "a <em>soft</em> b")

    def test_code(self):
        self.assertEqual(md("a `x=1` b"), "a <code>x=1</code> b")

    def test_link(self):
        self.assertEqual(md("[t](https://x.com)"), '<a href="https://x.com">t</a>')

    def test_emphasis_may_close_before_underscore(self):
        # physics notation: *k*_B
        self.assertEqual(md("the *k*_B constant"), "the <em>k</em>_B constant")

    def test_allowed_inline_html_survives(self):
        self.assertEqual(md("<i>T</i><sub>amb</sub>"), "<i>T</i><sub>amb</sub>")

    def test_other_html_stays_escaped(self):
        self.assertEqual(md("<script>x</script>"),
                         "&lt;script&gt;x&lt;/script&gt;")


class Regressions(unittest.TestCase):
    def test_emphasis_does_not_reach_into_code_spans(self):
        self.assertEqual(md("use `foo * bar * baz` here"),
                         "use <code>foo * bar * baz</code> here")

    def test_bold_does_not_reach_into_code_spans(self):
        self.assertEqual(md("use `a ** b` here"), "use <code>a ** b</code> here")

    def test_arithmetic_is_not_emphasis(self):
        self.assertEqual(md("compute 5 * 4 * 3 now"), "compute 5 * 4 * 3 now")

    def test_unclosed_display_math_does_not_crash(self):
        # used to raise IndexError walking off the end of the line list
        out = body("para\n\n$$ x = y\n")
        self.assertIn("eqfallback", out)

    def test_title_is_not_double_escaped(self):
        page = build("# Tea & Sympathy\n\ntext\n")
        self.assertIn("<title>Tea &amp; Sympathy</title>", page)
        self.assertNotIn("&amp;amp;", page)

    def test_escaped_pipe_stays_in_its_cell(self):
        rows = body("| a | b |\n|---|---|\n| x \\| y | z |\n")
        self.assertIn("<td>x | y</td>", rows)
        self.assertIn("<td>z</td>", rows)

    def test_pipe_inside_code_span_stays_in_its_cell(self):
        rows = body("| a | b |\n|---|---|\n| `x | y` | z |\n")
        self.assertIn("<code>x | y</code>", rows)

    def test_fenced_code_block(self):
        out = body("```python\nif a < b:\n    x = 1\n```\n")
        self.assertIn('<pre><code class="language-python">', out)
        self.assertIn("if a &lt; b:", out)
        self.assertIn("    x = 1", out)

    def test_markdown_inside_fence_is_literal(self):
        out = body("```\n**not bold** and *not em*\n```\n")
        self.assertIn("**not bold**", out)
        self.assertNotIn("<strong>", out)

    def test_unclosed_fence_does_not_hang(self):
        out = body("```\nx = 1\n")
        self.assertIn("x = 1", out)

    def test_javascript_url_is_neutralised(self):
        self.assertEqual(md("[click](javascript:alert(1))"),
                         '<a href="#">click</a>')

    def test_quote_cannot_escape_the_href_attribute(self):
        out = md('[x](https://a.com/"onmouseover="alert(1))')
        self.assertNotIn('onmouseover="alert', out)
        self.assertIn("&quot;", out)

    def test_balanced_parens_in_url(self):
        self.assertEqual(md("[F](https://en.wikipedia.org/wiki/Foo_(bar))"),
                         '<a href="https://en.wikipedia.org/wiki/Foo_(bar)">F</a>')

    def test_asterisk_in_url_is_not_emphasis(self):
        self.assertEqual(md("[t](https://x.com/*y*/z)"),
                         '<a href="https://x.com/*y*/z">t</a>')

    def test_byline_only_matches_the_head(self):
        # a bold sentence deep in the body must not be eaten as the byline
        src = "# T\n\n" + "filler\n\n" * 20 + "**Note.** a · b\n"
        page = build(src)
        self.assertNotIn('class="byline"', page)
        self.assertIn("<strong>Note.</strong>", page)

    def test_byline_shape_after_opening_prose_stays_in_place(self):
        page = build("# Essay\n\nIntroduction.\n\n**Cost** · per reader\n")
        self.assertNotIn('class="byline"', page)
        self.assertIn("<p>Introduction.</p>\n<p><strong>Cost</strong> · per reader</p>", page)

    def test_byline_lookup_skips_front_matter(self):
        src = "---\nnotes: |\n  draft\n**Hidden** · metadata\n...\n# Essay\n### Deck\n**Author** · date"
        page = build(src)
        self.assertNotIn("Hidden", page)
        self.assertIn('<p class="byline"><b>Author</b> · date</p>', page)

    def test_byline_at_the_head_is_lifted(self):
        page = build("# T\n\n**Florence** · 2026-08-07 · Rev. 4\n\nbody\n")
        self.assertIn('<p class="byline"><b>Florence</b> · 2026-08-07 · Rev. 4</p>', page)

    def test_ordered_and_bulleted_lists_do_not_merge(self):
        out = body("1. one\n2. two\n\n- alpha\n- beta\n")
        self.assertIn("<ol><li>one</li><li>two</li></ol>", out)
        self.assertIn("<ul><li>alpha</li><li>beta</li></ul>", out)

    def test_ordered_list_preserves_its_start(self):
        for marker, start in [("7", "7"), ("0", "0"), ("٠٧", "7")]:
            with self.subTest(marker=marker):
                out = body(f"{marker}. first\n1. second")
                self.assertEqual(out, f'<ol start="{start}"><li>first</li><li>second</li></ol>')

    def test_front_matter_is_not_prose(self):
        out = body("---\ntitle: x\ntags: [a]\n---\n\nreal text\n")
        self.assertNotIn("tags:", out)
        self.assertIn("<p>real text</p>", out)

    def test_null_bytes_cannot_forge_placeholders(self):
        # \x00c0\x00 is the internal placeholder syntax
        self.assertNotIn("\x00", md("literal \x00c0\x00 marker `real`"))


class FirstTry(unittest.TestCase):
    def test_bold_italic_closes_in_the_order_it_opened(self):
        self.assertIn("<strong><em>both</em></strong>", body("this is ***both*** at once"))

    def test_a_quotation_keeps_its_paragraphs(self):
        self.assertIn("<blockquote><p>one two</p><p>three</p></blockquote>", body("> one\n> two\n>\n> three"))
        self.assertIn("<blockquote><p>only</p></blockquote>", body(">\n> only\n>"))

    def test_a_missing_file_is_one_plain_line(self):
        r = subprocess.run([sys.executable, str(Path(__file__).with_name("essay2html.py")), "no-such-essay.md"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr.count("\n"), 1)
        self.assertIn("no-such-essay.md", r.stderr)


class HeadingLinks(unittest.TestCase):
    def test_fragment_matches_visible_heading_text(self):
        result = body("[Read results](#résultats-par-été)\n\n## **Résultats** par `été`!")
        self.assertIn('href="#résultats-par-été"', result)
        self.assertIn('<h2 id="résultats-par-été">', result)

    def test_title_and_sections_share_ids_in_source_order(self):
        for first_level, second_level in ((1, 2), (2, 1)):
            page = build(f"{'#' * first_level} Notes\n\n{'#' * second_level} Notes")
            self.assertIn(f'<h{first_level} id="notes">', page)
            self.assertIn(f'<h{second_level} id="notes-1">', page)

    def test_duplicate_and_explicitly_numbered_headings(self):
        result = body("## Notes\n## Notes-1\n### Notes\n#### Notes")
        for fragment in ("notes", "notes-1", "notes-2", "notes-3"):
            self.assertEqual(result.count(f'id="{fragment}"'), 1)


class Blocks(unittest.TestCase):
    def test_headings(self):
        self.assertIn('<h2 id="section">Section</h2>', body("# T\n\n## Section\n"))

    def test_deck(self):
        title, deck, _ = render("# Title\n\n### A subtitle\n\nbody\n")
        self.assertEqual(title, "Title")
        self.assertEqual(deck, "A subtitle")

    def test_blockquote(self):
        self.assertIn("<blockquote><p>quoted</p></blockquote>", body("> quoted\n"))

    def test_table_alignment(self):
        out = body("| a | b |\n|:--|--:|\n| 1 | 2 |\n")
        self.assertIn('<th style="text-align:left">a</th>', out)
        self.assertIn('<td style="text-align:right">2</td>', out)

    def test_abstract_panel(self):
        out = body("**Abstract.** The claim.\n")
        self.assertIn('<div class="abstract">', out)

    def test_known_equation_is_typeset(self):
        out = body(r"$$N = \frac{\left(E^3\,\sigma A\,t\right)^{1/4}}{k_B \ln 2}$$")
        self.assertIn('<div class="eq">', out)
        self.assertNotIn("eqfallback", out)

    def test_equation_lookup_ignores_line_breaks(self):
        out = body("$$\nN = \\frac{\\left(E^3\\,\\sigma A\\,t\\right)^{1/4}}{k_B \\ln 2}\n$$")
        self.assertIn('<div class="eq">', out)
        self.assertNotIn("eqfallback", out)


class Document(unittest.TestCase):
    def test_self_contained(self):
        page = build("# T\n\nbody\n", "t.md")
        for probe in ("http://", "https://", "src=", "@import"):
            self.assertNotIn(probe, page, f"page reaches outside for {probe!r}")

    def test_footer_is_overridable(self):
        self.assertIn("mine", build("# T\n\nx\n", footer="mine"))
        self.assertNotIn("<footer>", build("# T\n\nx\n", footer=""))

    def test_custom_equations(self):
        page = build("$$a+b$$", equations={"a+b": "<i>sum</i>"})
        self.assertIn("<i>sum</i>", page)

    def test_empty_input(self):
        self.assertIn("</html>", build(""))



class Review(unittest.TestCase):
    """Found by an outside review (CodeRabbit, 2026-12-07); each shipped."""

    def test_a_control_character_cannot_smuggle_a_scheme(self):
        self.assertIn('href="#"', md("[x](\x01javascript:alert(1))"))
        self.assertIn('href="https://a.b/c"', md("[ok](https://a.b/c)"))

    def test_tags_in_code_stay_literal(self):
        out = md("`<i>T</i>` and <i>this</i>")
        self.assertIn("<code>&lt;i&gt;T&lt;/i&gt;</code>", out)
        self.assertIn("<i>this</i>", out)

    def test_a_shorter_fence_stays_inside_a_longer_one(self):
        self.assertIn("<pre><code>```\ninner\n```</code></pre>", body("````\n```\ninner\n```\n````\n\nafter\n"))

    def test_a_byline_in_fenced_code_is_code(self):
        out = build("# T\n\n```\n**Author** · date\n```\n")
        self.assertNotIn('class="byline"', out)
        self.assertIn("**Author** · date</code>", out)

    def test_math_fence_is_display_maths(self):
        self.assertIn('class="eq', body("```math\nx^2\n```\n"))


def _render_quiet(md_text, equations=None):
    err = io.StringIO()
    with redirect_stderr(err):
        res = render(md_text, equations)
    return res, err.getvalue()


class ColdReviewTests(unittest.TestCase):
    def test_01_triple_backtick_inline_code_at_line_start_does_not_swallow_essay(self):
        """opening fence regex does not forbid backticks in the info string, so a
        paragraph starting with ```foo``` deletes the rest of that line and
        swallows the entire remainder of the essay as an unclosed code block."""
        src = "```foo``` is inline code.\n\n## Second Section\n\nImportant paragraph.\n"
        _, _, body = render(src)
        self.assertIn("is inline code.", body, "prose after ```foo``` on line 1 was silently deleted")
        self.assertRegex(body, r"<h2\b[^>]*>Second Section</h2>", "subsequent heading was swallowed into <pre>")
        self.assertIn("<p>Important paragraph.</p>", body, "subsequent paragraph was swallowed into <pre>")

    def test_02_split_cells_preserves_backslashes_inside_inline_code_and_escaped_backslash_before_pipe(self):
        """backslash escaping runs even when in_code is True, so `C:\\` escapes its
        closing backtick and merges columns, `\\.` loses its backslash, and a
        cell ending with `\\\\|` appends a spurious empty cell."""
        with self.subTest("code_span_ending_with_backslash"):
            _, _, body = render("| Path | Meaning |\n|---|---|\n| `C:\\` | Root dir |\n")
            self.assertIn("<td><code>C:\\</code></td>", body)
            self.assertIn("<td>Root dir</td>", body)

        with self.subTest("regex_escape_inside_code_span"):
            _, _, body = render("| Regex | Meaning |\n|---|---|\n| `\\.` | literal dot |\n")
            self.assertIn("<td><code>\\.</code></td>", body)

        with self.subTest("escaped_backslash_before_closing_pipe"):
            self.assertEqual(split_cells(r"| a | b \\|"), ["a", "b \\"])

    def test_03_indented_list_continuation_starting_with_number_is_not_split(self):
        """list item regex runs on lines[i].strip() before checking indentation,
        splitting a wrapped continuation line starting with `1984.` into a new
        item and silently deleting `1984.` from the essay."""
        src = "1. Orwell wrote a novel titled\n   1984. It was published in 1949.\n"
        _, _, body = render(src)
        self.assertEqual(body.count("<li>"), 1, f"indented continuation was split into multiple items: {body}")
        self.assertIn("1984.", body, "leading year '1984.' on indented continuation line was silently deleted")

    def test_04_display_math_delimiting_does_not_swallow_trailing_prose_or_strip_escaped_dollar(self):
        """extracting TeX with body.strip().strip('$') breaks when prose follows
        closing $$ on the same line (swallowing the prose and breaking lookup)
        and eats the '$' from a trailing '\\$' inside the equation."""
        with self.subTest("trailing_prose_after_closing_dollars"):
            (_, _, body), _ = _render_quiet(
                "$$E = mc^2$$ is Einstein's relation.\n",
                equations={"E = mc^2": "<i>E</i> = <i>mc</i><sup>2</sup>"},
            )
            self.assertIn('<div class="eq"><i>E</i> = <i>mc</i><sup>2</sup></div>', body)
            self.assertNotIn("$$", body)
            self.assertIn("is Einstein's relation.", body)
            self.assertNotIn("eqfallback", body)

        with self.subTest("escaped_dollar_at_end_of_equation"):
            (_, _, body), _ = _render_quiet(r"$$5\$$$" + "\n")
            self.assertIn(r"5\$", body, "strip('$') ate the literal dollar in \\$")

    def test_05_abstract_and_signature_postprocessing_respect_document_position(self):
        """unanchored re.sub(..., count=1) converts a quoted or later-section
        **Abstract.** into .abstract, and lets an opening epigraph attribution
        hijack .sig while leaving the actual closing signature unstyled."""
        with self.subTest("quoted_abstract_stays_blockquote_prose"):
            _, _, body = render("Intro paragraph.\n\n> **Abstract.** Quoted abstract.\n")
            self.assertNotIn('class="abstract"', body)

        with self.subTest("later_section_abstract_stays_paragraph"):
            _, _, body = render("Opening paragraph.\n\n## Notes\n\n**Abstract.** Not the opening abstract.\n")
            self.assertNotIn('class="abstract"', body)

        with self.subTest("epigraph_does_not_hijack_closing_signature"):
            _, _, body = render("> Quote.\n\n*— Plato*\n\nBody paragraph.\n\n*— A. Author*\n")
            self.assertNotIn('<p class="sig">— Plato</p>', body)
            self.assertIn('<p class="sig">— A. Author</p>', body)

    def test_06_inline_tags_do_not_corrupt_link_hrefs_or_document_title(self):
        """INLINE_TAGS runs before keep_link, leaving unescaped <i> inside href
        attributes and causing <[^>]+> stripping to break <title> (and PR #1's
        heading_id)."""
        page = build("# [x](https://a.com/<i>b)\n\nbody\n")
        title_tag = re.search(r"<title>.*?</title>", page).group(0)
        h1_tag = re.search(r"<h1[^>]*>.*?</h1>", page).group(0)
        self.assertNotIn('href="https://a.com/<i>', h1_tag, "raw <i> tag was injected into href attribute")
        self.assertEqual(title_tag, "<title>x</title>", "raw <i> inside href corrupted <title> tag stripping")

    def test_07_combined_bold_and_italic_produces_properly_nested_html(self):
        """***bold italic*** and **bold *and italic*** produce misnested invalid
        HTML (`<strong><em>...</strong></em>`)."""
        with self.subTest("triple_asterisks"):
            out = inline(esc("a ***bold italic*** b"))
            self.assertNotIn("</strong></em>", out)
            self.assertIn(out, ("a <strong><em>bold italic</em></strong> b",
                                "a <em><strong>bold italic</strong></em> b"))

        with self.subTest("italic_at_end_of_bold"):
            out = inline(esc("**bold *and italic***"))
            self.assertNotIn("</strong></em>", out)
            self.assertEqual(out, "<strong>bold <em>and italic</em></strong>")

    def test_08_byline_does_not_split_multiline_paragraph_and_handles_deck_without_title(self):
        """(a) both main and pr-1 tear line 1 of an opening multi-line paragraph
        matching `**Term** · ...` into <p class="byline">, orphaning line 2;
        (b) PR #1 additionally regresses on `### Deck` without `# Title`,
        failing to lift the following byline (which main lifted)."""
        with self.subTest("multiline_opening_paragraph_not_torn_into_byline"):
            page = build("# Essay\n\n**Theorem 1** · Every compact set\nis closed and bounded.\n")
            wrap = re.search(r'<div class="wrap">(.*?)</div>', page, re.S).group(1).strip()
            self.assertNotIn('class="byline"', wrap)
            self.assertIn(
                "<p><strong>Theorem 1</strong> · Every compact set is closed and bounded.</p>",
                wrap,
            )

        with self.subTest("pr1_regression_deck_without_title_still_lifts_byline"):
            page = build("### A subtitle\n\n**Author** · 2026-08-07\n\nBody.\n")
            wrap = re.search(r'<div class="wrap">(.*?)</div>', page, re.S).group(1).strip()
            self.assertIn('<p class="deck">A subtitle</p>', wrap)
            self.assertIn('<p class="byline"><b>Author</b> · 2026-08-07</p>', wrap)


class WhatTheEssaysNeed(unittest.TestCase):
    """Things real essays do, which a fix must not take away."""

    def test_italics_close_before_a_greek_letter_or_a_raised_or_lowered_digit(self):
        for src, want in (("*H*₂(x)", "<em>H</em>₂(x)"), ("*r*³", "<em>r</em>³"), ("*C*λ", "<em>C</em>λ")):
            self.assertEqual(inline(esc(src)), want)

    def test_a_year_that_starts_a_wrapped_line_stays_in_a_bulleted_item_too(self):
        _, _, body = render("- He wrote it in\n  1984. It sold.\n- Next\n")
        self.assertEqual(body, "<ul><li>He wrote it in 1984. It sold.</li><li>Next</li></ul>")

    def test_a_date_that_starts_a_wrapped_line_is_not_eaten(self):
        out = body("1. This policy took effect on January\n   1. It remains in force.\n2. Next.\n")
        self.assertEqual(out.count("<li>"), 2, out)
        self.assertIn("January 1. It remains in force.", out)
        # the column is the current item's: "10." is wider than "9."
        out = body("9. Nine\n10. Ten ends in May\n    2. And goes on.\n11. Eleven\n")
        self.assertEqual(out.count("<li>"), 3, out)
        self.assertIn("May 2. And goes on.", out)

    def test_a_numbered_list_under_a_finished_item_is_still_a_list(self):
        out = body("- **Two things:**\n  1. The first.\n  2. The second.\n- Next\n")
        self.assertIn("<ol><li>The first.</li><li>The second.</li></ol>", out)
        self.assertEqual(out.count("<ul>"), 2, out)

    def test_a_full_stop_need_not_end_the_sentence(self):
        for src, want in (("1. Effective Jan.\n   1. It remains in force.\n", "Effective Jan. 1. It remains in force."),
                          ("- See Fig.\n  1. The curve rises.\n- Next\n", "See Fig. 1. The curve rises.")):
            out = body(src)
            self.assertIn(f"<li>{want}</li>", out)
        out = body("- See Fig.\n  1. The curve rises.\n\n  2. Other\n")          # beyond a blank line it doesn't count
        self.assertIn("<li>See Fig. 1. The curve rises.</li>", out)
        out = body("- Three separate things.\n  1. One,\n     wrapped.\n  2. Two.\n")   # with a 2 below it, it is a list
        self.assertIn("<ol><li>One, wrapped.</li><li>Two.</li></ol>", out)

    def test_numbered_items_still_count_when_the_whole_list_is_indented(self):
        _, _, body = render("  1. a\n  2. b\n  3. c\n")
        self.assertEqual(body.count("<li>"), 3)

    def test_an_unclosed_equation_ends_at_the_next_empty_line(self):
        (_, _, body), said = _render_quiet("$$x = y\n\n## Next\n\nStill here.\n")
        self.assertIn("Still here.", body)
        self.assertIn(">Next</h2>", body)
        self.assertEqual(said.count("warning"), 1)

    def test_a_double_backtick_span_holds_a_backtick(self):
        self.assertEqual(inline(esc("`` a`b ``")), "<code>a`b</code>")

    def test_a_pipe_in_code_can_be_escaped(self):
        self.assertEqual(split_cells(r"| `a\|b` | c |"), ["`a|b`", "c"])

    def test_a_footer_may_hold_braces(self):
        self.assertIn("<footer>{2026} x.md</footer>", build("Hi.\n", "x.md", footer="{2026} {src}"))

    def test_windows_line_ends_leave_nothing_behind(self):
        self.assertEqual(build("# T\r\n\r\n**A** · 2026\r\n\r\nHi.\r\n"), build("# T\n\n**A** · 2026\n\nHi.\n"))


class LostText(unittest.TestCase):
    """Prose and numbers must never be silently eaten or melted into adjacent items."""

    def test_leading_horizontal_rule_followed_by_second_rule_does_not_eat_prose(self):
        src = "---\n\nFirst half of essay.\n\n---\n\nSecond half.\n"
        out = body(src)
        self.assertIn("First half of essay.", out)
        self.assertIn("Second half.", out)
        # Empty YAML front matter and real YAML front matter still strip cleanly.
        self.assertEqual(body("---\n---\n\nReal body.\n"), "<p>Real body.</p>")
        self.assertEqual(body("---\ntitle: X\n---\n\nReal body.\n"), "<p>Real body.</p>")

    def test_wrapped_paragraph_line_starting_with_year_or_date_stays_prose(self):
        with self.subTest("wrapped_year"):
            out = body("Orwell wrote a novel titled\n1984. It was published in June.\n")
            self.assertNotIn("<ol", out)
            self.assertIn("1984. It was published in June.", out)

        with self.subTest("wrapped_one_after_month_or_abbreviation"):
            for src, want in (
                ("This policy took effect on January\n1. It remains in force.\n",
                 "January 1. It remains in force."),
                ("See Fig.\n1. The curve rises.\n",
                 "See Fig. 1. The curve rises."),
            ):
                out = body(src)
                self.assertNotIn("<ol", out)
                self.assertIn(want, out)

        with self.subTest("consecutive_continued_list_after_paragraph_still_becomes_list"):
            out = body("Additions after goal 6:\n7. First\n8. Second\n9. Third\n")
            self.assertIn('<ol start="7"><li>First</li><li>Second</li><li>Third</li></ol>', out)

        with self.subTest("numbered_list_after_paragraph_still_becomes_list"):
            out = body("Two things:\n1. First.\n2. Second.\n")
            self.assertIn("<ol><li>First.</li><li>Second.</li></ol>", out)

    def test_two_space_indented_number_in_numbered_list_is_not_dropped(self):
        out = body("1. Orwell wrote a novel titled\n  1984. It was published in 1949.\n")
        self.assertEqual(out.count("<li>"), 1, out)
        self.assertIn("1984. It was published in 1949.", out)

        out2 = body("10. Ten ends in May\n  2. And goes on.\n11. Eleven\n")
        self.assertEqual(out2.count("<li>"), 2, out2)
        self.assertIn("May 2. And goes on.", out2)

    def test_numbered_items_under_bullets_and_under_numbers(self):
        with self.subTest("numbered_under_bullets"):
            out = body("- main\n  1. sub one\n  2. sub two\n- next\n")
            self.assertEqual(out.count("<li>"), 4, out)
            self.assertIn("<ol><li>sub one</li><li>sub two</li></ol>", out)

        with self.subTest("numbered_under_numbers"):
            out = body("1. main\n   1. sub one\n   2. sub two\n2. next\n")
            self.assertEqual(
                out,
                "<ol><li>main</li></ol>\n<ol><li>sub one</li><li>sub two</li></ol>\n<ol start=\"2\"><li>next</li></ol>",
            )

        with self.subTest("bullets_under_bullets_and_wrapped_year"):
            out = body("- top\n  - Orwell wrote\n    1984. It was famous.\n  - tail\n")
            self.assertEqual(out.count("<li>"), 3, out)
            self.assertIn("<li>Orwell wrote 1984. It was famous.</li>", out)


def _wrap_fragment(page_html):
    m = re.search(r'<div class="wrap">(.*?)</div>\s*<script>', page_html, re.S)
    chunk = m.group(1) if m else page_html
    return re.sub(r"<footer>.*?</footer>", "", chunk, flags=re.S)


def _visible_page_text(page_html):
    return html.unescape(re.sub(r"<[^>]+>", " ", _wrap_fragment(page_html)))


class _StructureParser(HTMLParser):
    """Parse rendered body HTML into structural element counts and nesting errors."""

    VOID = frozenset({"hr", "br", "meta", "img", "input", "link"})

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.counts = Counter()
        self.errors = []
        self._stack = []

    def handle_starttag(self, tag, attrs):
        cls = set(dict(attrs).get("class", "").split())
        if tag == "p" and cls & {"deck", "byline", "sig"}:
            for c in sorted(cls & {"deck", "byline", "sig"}):
                self.counts[f"p.{c}"] += 1
        elif tag == "div" and "abstract" in cls:
            self.counts["div.abstract"] += 1
        elif tag == "div" and "eq" in cls:
            self.counts["div.eqfallback" if "eqfallback" in cls else "div.eq"] += 1
        elif tag == "code" and self._stack and self._stack[-1] == "pre":
            pass
        elif tag != "div":
            self.counts[tag] += 1
        if tag not in self.VOID:
            self._stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if not self._stack or self._stack[-1] != tag:
            self.errors.append(f"unexpected </{tag}> with open stack {self._stack!r}")
            if tag in self._stack:
                while self._stack and self._stack[-1] != tag:
                    self._stack.pop()
                if self._stack:
                    self._stack.pop()
        else:
            self._stack.pop()


def _page_structure(page_html):
    parser = _StructureParser()
    parser.feed(_wrap_fragment(page_html))
    parser.close()
    if parser._stack:
        parser.errors.append(f"unclosed tags {parser._stack!r}")
    return parser.counts, parser.errors


def _extract_source_words(md_text, equations):
    lines = md_text.splitlines()
    i = after_front_matter(lines)
    kept = []
    n = len(lines)
    while i < n:
        st = lines[i].strip()
        mf = re.match(r"^(`{3,}(?=[^`]*$)|~{3,})\s*([\w+.\-]*)", st)
        if mf:
            fence, lang = mf.group(1), mf.group(2)
            closing = re.compile(re.escape(fence[0]) + "{%d,}$" % len(fence))
            i += 1
            buf = []
            while i < n and not closing.match(lines[i].strip()):
                buf.append(lines[i])
                i += 1
            i += 1
            if lang == "math":
                tex = re.sub(r"\s+", " ", " ".join(buf).strip())
                if tex not in equations:
                    kept.append(tex)
            else:
                kept.extend(buf)
            continue
        if st.startswith("$$"):
            parts, seg, k, rest = [], st[2:], i, None
            while rest is None:
                if mc := re.match(r"((?:\\.|[^\\])*?)\$\$", seg):
                    parts.append(mc.group(1))
                    rest = seg[mc.end():].strip()
                    break
                parts.append(seg)
                k += 1
                if k == n:
                    break
                seg = lines[k].strip()
            tex = re.sub(r"\s+", " ", " ".join(parts)).strip()
            if tex not in equations:
                kept.append(tex)
            if rest:
                kept.append(rest)
            i = k + 1
            continue
        if re.match(r"^\|[\s:|-]+\|?$", st) or re.fullmatch(r"-{3,}|\*{3,}|_{3,}", st):
            i += 1
            continue
        line = re.sub(r"^#{1,4}\s+", "", st)
        line = re.sub(r"^>+\s*", "", line)
        line = re.sub(r"^([-*+]|\d+\.)\s+", "", line)
        line = re.sub(r"\[([^\]]+)\]\(((?:[^()\s]|\([^()\s]*\))+)\)", r"\1", line)
        line = re.sub(r"</?(?:i|b|em|strong|sub|sup|br\s*/?)>", " ", line)
        kept.append(line)
        i += 1
    return re.findall(r"[A-Za-z0-9_]+", "\n".join(kept))


TRACKED_STRUCTURE_KEYS = (
    "h1", "h2", "h3", "h4", "p.deck", "p.byline", "p.sig",
    "div.abstract", "div.eq", "div.eqfallback",
    "pre", "li", "blockquote", "table", "hr",
    "strong", "em", "code", "a",
)


def _generate_random_essay(rng, doc_id):
    expected_words = []
    expected_counts = Counter()
    blocks = []
    counter = [0]
    has_body = False
    has_deck = False

    def tok(prefix="w"):
        counter[0] += 1
        word = f"{prefix}{doc_id}x{counter[0]}"
        expected_words.append(word)
        return word

    def inline_piece():
        kind = rng.choice([
            "plain", "bold", "italic", "italic_sub", "italic_greek",
            "italic_under", "code", "link", "html_ok", "html_esc", "arith",
        ])
        w1 = tok()
        if kind == "plain":
            return w1
        if kind == "bold":
            expected_counts["strong"] += 1
            return f"**{w1} {tok()}**"
        if kind == "italic":
            expected_counts["em"] += 1
            return f"*{w1}*"
        if kind == "italic_sub":
            expected_counts["em"] += 1
            return f"*{w1}*" + rng.choice(["₀", "₁", "₂", "²"])
        if kind == "italic_greek":
            expected_counts["em"] += 1
            return f"*{w1}*" + rng.choice(["λ", "α", "π"])
        if kind == "italic_under":
            expected_counts["em"] += 1
            return f"*{w1}*_B"
        if kind == "code":
            expected_counts["code"] += 1
            return f"`{w1} * {tok()}`"
        if kind == "link":
            expected_counts["a"] += 1
            url = rng.choice([
                f"https://example.com/p_{doc_id}",
                "https://example.com/Foo_(bar)",
                "https://example.com/*star*/x",
            ])
            return f"[{w1} {tok()}]({url})"
        if kind == "html_ok":
            return f"<i>{w1}</i><sub>{tok()}</sub>"
        if kind == "html_esc":
            return f"<{w1}> {tok()}"
        return f"{w1} * {tok()} * {tok()}"

    lead_kind = rng.random()
    has_leading_rule = False
    if lead_kind < 0.25:
        close = rng.choice(["---", "..."])
        blocks.append(f"---\ntitle: frontmatter{doc_id}\n{close}")
    elif lead_kind < 0.35:
        has_leading_rule = True
        blocks.append("---")

    has_title = rng.random() < 0.60
    if has_title:
        expected_counts["h1"] += 1
        blocks.append(f"# {tok('title')} {inline_piece()}")
    if rng.random() < 0.35:
        has_deck = True
        expected_counts["p.deck"] += 1
        blocks.append(f"### {tok('deck')} {tok()}")
    if has_title and not has_leading_rule and rng.random() < 0.35:
        expected_counts["p.byline"] += 1
        blocks.append(f"**{tok('auth')}** · {tok('date')}")
    if rng.random() < 0.25:
        has_body = True
        expected_counts["div.abstract"] += 1
        expected_counts["strong"] += 1
        blocks.append(f"**Abstract.** {tok()} {inline_piece()}")

    for _ in range(rng.randint(2, 6)):
        btype = rng.choice([
            "para", "heading", "ul", "ul_sub", "ol", "ol_nested",
            "blockquote", "fence", "fence_info", "table", "hr",
            "math_known", "math_unknown", "tricky_para",
        ])
        if btype == "para":
            lines = [" ".join(inline_piece() for _ in range(rng.randint(1, 3)))
                     for _ in range(rng.randint(1, 2))]
            blocks.append("\n".join(lines))
            has_body = True
        elif btype == "tricky_para":
            choice = rng.choice([
                "triple_tick_start", "wrapped_year", "wrapped_abbrev_one",
                "pipe_no_sep", "hash5", "dollar_inline",
            ])
            if choice == "triple_tick_start":
                expected_counts["code"] += 1
                blocks.append(f"```{tok()}``` {tok()} {tok()}")
            elif choice == "wrapped_year":
                yr = str(rng.randint(1900, 2099))
                expected_words.append(yr)
                blocks.append(f"{tok()} {tok()}\n{yr}. {tok()} {tok()}")
            elif choice == "wrapped_abbrev_one":
                expected_words.append("1")
                blocks.append(f"See Fig.\n1. {tok()} {tok()}")
            elif choice == "pipe_no_sep":
                blocks.append(f"| {tok()} | {tok()} |")
            elif choice == "hash5":
                blocks.append(f"##### {tok()} {tok()}")
            else:
                blocks.append(f"{tok()} costs $5 and {tok()} costs $10.")
            has_body = True
        elif btype == "heading":
            lvl = rng.choice(["##", "###", "####"])
            if lvl == "###" and not has_deck and not has_body:
                has_deck = True
                expected_counts["p.deck"] += 1
            else:
                expected_counts[f"h{len(lvl)}"] += 1
                has_body = True
            blocks.append(f"{lvl} {inline_piece()} {tok()}")
        elif btype == "ul":
            items = []
            for _ in range(rng.randint(1, 3)):
                mark = rng.choice(["-", "*", "+"])
                line = f"{mark} {inline_piece()}"
                expected_counts["li"] += 1
                if rng.random() < 0.45:
                    if rng.random() < 0.5:
                        yr = str(rng.randint(1900, 2099))
                        expected_words.append(yr)
                        line += f"\n   {yr}. {tok()}"
                    else:
                        line += f"\n   {tok()} {tok()}"
                items.append(line)
            blocks.append("\n".join(items))
            has_body = True
        elif btype == "ul_sub":
            lines = [f"- {inline_piece()}"]
            expected_counts["li"] += 1
            if rng.random() < 0.5:
                for _ in range(rng.randint(1, 3)):
                    sub = f"  - {inline_piece()}"
                    expected_counts["li"] += 1
                    if rng.random() < 0.35:
                        yr = str(rng.randint(1900, 2099))
                        expected_words.append(yr)
                        sub += f"\n    {yr}. {tok()}"
                    lines.append(sub)
            else:
                lines.extend([f"  1. {tok()}", f"  2. {tok()}"])
                expected_counts["li"] += 2
            lines.append(f"- {tok()}")
            expected_counts["li"] += 1
            blocks.append("\n".join(lines))
            has_body = True
        elif btype == "ol":
            start = rng.choice([1, 1, 7, 12])
            items = []
            for j in range(rng.randint(1, 3)):
                line = f"{start + j}. {inline_piece()}"
                expected_counts["li"] += 1
                if rng.random() < 0.45:
                    r = rng.random()
                    if r < 0.35:
                        yr = str(rng.randint(1900, 2099))
                        expected_words.append(yr)
                        pad = rng.choice(["  ", "   "])
                        line += f"\n{pad}{yr}. {tok()}"
                    elif r < 0.65:
                        expected_words.append("1")
                        line += f" Fig.\n   1. {tok()}"
                    else:
                        line += f"\n   {tok()} {tok()}"
                items.append(line)
            blocks.append("\n".join(items))
            has_body = True
        elif btype == "ol_nested":
            lines = [f"1. {tok()}"]
            expected_counts["li"] += 1
            if rng.random() < 0.5:
                lines.extend([f"   - {tok()}", f"   - {tok()}"])
            else:
                lines.extend([f"   1. {tok()}", f"   2. {tok()}"])
            expected_counts["li"] += 2
            lines.append(f"2. {tok()}")
            expected_counts["li"] += 1
            blocks.append("\n".join(lines))
            has_body = True
        elif btype == "blockquote":
            blocks.append("\n".join(f"> {inline_piece()}" for _ in range(rng.randint(1, 3))))
            expected_counts["blockquote"] += 1
            has_body = True
        elif btype == "fence":
            tick = rng.choice(["```", "````", "~~~"])
            lang = rng.choice(["", "python", "sh", "c++"])
            inner = [f"{tok()} = {tok()}"]
            if tick == "````":
                inner += ["```", tok(), "```"]
            blocks.append(f"{tick}{lang}\n" + "\n".join(inner) + f"\n{tick}")
            expected_counts["pre"] += 1
            has_body = True
        elif btype == "fence_info":
            opener, closer = rng.choice([
                ('```python title="a.py"', "```"),
                ("```{.python}", "```"),
                ("~~~python title=x", "~~~"),
                ("~~~foo~~~", "~~~"),
            ])
            blocks.append(f"{opener}\n{tok()} = {tok()}\n{closer}")
            expected_counts["pre"] += 1
            has_body = True
        elif btype == "table":
            h1, h2 = tok(), tok()
            if rng.random() < 0.5:
                c1 = f"`{tok()} | {tok()}`"
                expected_counts["code"] += 1
            else:
                c1 = f"{tok()} \\| {tok()}"
            c2 = tok()
            blocks.append(f"| {h1} | {h2} |\n| :--- | ---: |\n| {c1} | {c2} |")
            expected_counts["table"] += 1
            has_body = True
        elif btype == "hr":
            blocks.append(rng.choice(["---", "***", "___"]))
            if has_body:
                expected_counts["hr"] += 1
        elif btype == "math_known":
            k = rng.choice(list(EQUATIONS.keys()))
            blocks.append(f"$${k}$$ {tok()} {tok()}" if rng.random() < 0.4 else f"$${k}$$")
            expected_counts["div.eq"] += 1
            has_body = True
        else:
            w = tok("eq")
            kind = rng.choice(["inline_tail", "multiline", "fence", "esc_dollar"])
            if kind == "inline_tail":
                blocks.append(f"$${w} + 1$$ {tok()}")
            elif kind == "multiline":
                blocks.append(f"$$\n{w} = 2\n$$")
            elif kind == "esc_dollar":
                blocks.append(f"$${w}\\$$$")
            else:
                blocks.append(f"```math\n{w} = 3\n```")
            expected_counts["div.eqfallback"] += 1
            has_body = True

    if has_body and rng.random() < 0.30:
        if blocks and blocks[-1].startswith(">"):
            blocks.append("---")
            expected_counts["hr"] += 1
        blocks.append(f"*— {tok('sig')}*")
        expected_counts["p.sig"] += 1
    return "\n\n".join(blocks) + "\n", expected_words, expected_counts


class WordAndStructurePreservation(unittest.TestCase):
    """No source word or block/inline structure may silently vanish or melt."""

    def test_example_md_preserves_every_word_and_structure(self):
        src = (Path(__file__).resolve().parent / "example.md").read_text(encoding="utf-8")
        expected = _extract_source_words(src, EQUATIONS)
        with redirect_stderr(io.StringIO()):
            page = build(src, "example.md")
        visible = _visible_page_text(page)
        missing = [w for w in expected if w not in visible]
        self.assertEqual(missing, [], f"words missing from rendered example.md: {missing}")

        counts, errors = _page_structure(page)
        self.assertEqual(errors, [], f"HTML nesting errors in example.md: {errors}")
        expected_structure = {
            "h1": 1, "h2": 5, "p": 6, "p.deck": 1, "p.byline": 1, "p.sig": 1,
            "div.abstract": 1, "div.eq": 1, "div.eqfallback": 1,
            "pre": 1, "ul": 1, "ol": 1, "li": 4, "blockquote": 1,
            "table": 1, "tr": 4, "th": 4, "td": 12, "hr": 1,
            "strong": 2, "em": 2, "code": 3, "a": 1, "sub": 2, "sup": 3,
        }
        for key, want in expected_structure.items():
            self.assertEqual(counts[key], want, f"example.md {key}: got {counts[key]}, want {want}")

    def test_two_thousand_random_documents_preserve_words_and_structure(self):
        rng = random.Random(20261225)
        for doc_id in range(2000):
            src, expected_words, expected_counts = _generate_random_essay(rng, doc_id)
            with redirect_stderr(io.StringIO()):
                page = build(src, f"doc{doc_id}.md")
            visible = _visible_page_text(page)
            missing = [w for w in expected_words if w not in visible]
            self.assertEqual(missing, [], f"doc #{doc_id} lost words {missing[:5]}:\n{src}")
            actual_counts, errors = _page_structure(page)
            self.assertEqual(errors, [], f"doc #{doc_id} HTML nesting errors {errors}:\n{src}")
            diffs = {
                k: (actual_counts[k], expected_counts[k])
                for k in TRACKED_STRUCTURE_KEYS
                if actual_counts[k] != expected_counts[k]
            }
            self.assertEqual(diffs, {}, f"doc #{doc_id} structural mismatch (got, want) {diffs}:\n{src}")


class InlineAndEnds(unittest.TestCase):
    """Nested emphasis, non-ASCII Latin emphasis boundaries, abstract preambles, and signatures."""

    def _inline_structure(self, html_fragment):
        class _Parser(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=False)
                self.counts = Counter()
                self.errors = []
                self.stack = []

            def handle_starttag(self, tag, attrs):
                self.counts[tag] += 1
                if tag != "br":
                    self.stack.append(tag)

            def handle_endtag(self, tag):
                if tag == "br":
                    return
                if not self.stack or self.stack[-1] != tag:
                    self.errors.append(f"unexpected </{tag}> with open {self.stack!r}")
                else:
                    self.stack.pop()

        p = _Parser()
        p.feed(html_fragment)
        p.close()
        if p.stack:
            p.errors.append(f"unclosed {p.stack!r}")
        return p.counts, p.errors

    def test_combined_bold_and_italic_nests_cleanly(self):
        cases = [
            ("triple_asterisks", "a ***bold italic*** b", "a <strong><em>bold italic</em></strong> b", {"strong": 1, "em": 1}),
            ("italic_at_end_of_bold", "**bold *and italic***", "<strong>bold <em>and italic</em></strong>", {"strong": 1, "em": 1}),
            ("bold_at_end_of_italic", "*italic **and bold***", "<em>italic <strong>and bold</strong></em>", {"strong": 1, "em": 1}),
            ("italic_at_start_of_bold", "***italic* and bold**", "<strong><em>italic</em> and bold</strong>", {"strong": 1, "em": 1}),
            ("bold_at_start_of_italic", "***bold** and italic*", "<em><strong>bold</strong> and italic</em>", {"strong": 1, "em": 1}),
            ("two_italics_inside_bold", "***one* and *two***", "<strong><em>one</em> and <em>two</em></strong>", {"strong": 1, "em": 2}),
        ]
        for name, src, want, want_counts in cases:
            with self.subTest(name):
                out = md(src)
                self.assertEqual(out, want)
                counts, errors = self._inline_structure(out)
                self.assertEqual(errors, [], f"misnested HTML: {out}")
                for tag, n in want_counts.items():
                    self.assertEqual(counts[tag], n)

    def test_emphasis_blocks_non_ascii_latin_while_keeping_math(self):
        for name, src, want in (
            ("subscript_zero", "*u*₀", "<em>u</em>₀"),
            ("subscript_two", "*E*₂", "<em>E</em>₂"),
            ("subscript_one", "*q*₁", "<em>q</em>₁"),
            ("superscript_two", "*x*²", "<em>x</em>²"),
            ("superscript_n", "*x*ⁿ", "<em>x</em>ⁿ"),
            ("subscript_i", "*a*ᵢ", "<em>a</em>ᵢ"),
            ("greek_lambda", "*C*λ", "<em>C</em>λ"),
            ("greek_pi", "*k*π", "<em>k</em>π"),
            ("greek_alpha", "*T*α", "<em>T</em>α"),
            ("underscore", "*k*_B", "<em>k</em>_B"),
            ("times_sign", "*a*×*b*", "<em>a</em>×<em>b</em>"),
        ):
            with self.subTest(name):
                self.assertEqual(md(src), want)

        for name, src in (
            ("norwegian_o", "*b*ø"),
            ("norwegian_aa", "*b*å"),
            ("accented_e", "*r*ésumé"),
            ("mid_word_norwegian", "a*b*ø"),
            ("ascii_letter", "*b*c"),
            ("ascii_digit", "*b*1"),
        ):
            with self.subTest(name):
                self.assertEqual(md(src), src)
        self.assertNotIn("<em>", md("***b***å"))

    def test_abstract_panel_after_version_line_rule_or_epigraph(self):
        with self.subTest("after_version_line"):
            page = build("# Title\n\nManuscript, third version, 24 December 2026.\n\n**Abstract.** The claim.\n")
            self.assertEqual(page.count('class="abstract"'), 1)

        with self.subTest("after_version_line_and_rule"):
            page = build("# Title\n\nManuscript, third version.\n\n---\n\n**Abstract.** The claim.\n")
            self.assertEqual(page.count('class="abstract"'), 1)

        with self.subTest("after_epigraph"):
            page = build("# Title\n\n> Quote.\n\n*— Plato*\n\n**Abstract.** The claim.\n")
            self.assertEqual(page.count('class="abstract"'), 1)

        with self.subTest("render_directly_with_byline_before_abstract"):
            out = body("# Title\n\n**Author** · 2026-12-24\n\n**Abstract.** The claim.\n")
            self.assertEqual(out.count('class="abstract"'), 1)

        with self.subTest("not_after_section_heading_or_deep_prose"):
            self.assertNotIn('class="abstract"', body("## Notes\n\n**Abstract.** Not opening.\n"))
            self.assertNotIn('class="abstract"', body("One.\n\nTwo.\n\nThree.\n\n**Abstract.** Too late.\n"))

    def test_signature_with_epigraphs_and_ps(self):
        with self.subTest("signature_before_rule_and_ps"):
            out = body("Body paragraph.\n\n*— Florence*\n\n---\n\nP.S. Remember this.\n")
            self.assertEqual(out.count('class="sig"'), 1)
            self.assertIn('<p class="sig">— Florence</p>', out)

        with self.subTest("signature_before_ps_without_rule"):
            out = body("Body paragraph.\n\n*— Florence*\n\nP.S. Remember this.\n")
            self.assertEqual(out.count('class="sig"'), 1)
            self.assertIn('<p class="sig">— Florence</p>', out)

        with self.subTest("signature_before_rule_and_references_with_epigraph"):
            src = (
                "> An epigraph.\n\n*— Plato*\n\n"
                "Body paragraph.\n\n*— Florence*\n\n---\n\n## References\n\n1. Smith (2020).\n"
            )
            out = body(src)
            self.assertNotIn('<p class="sig">— Plato</p>', out)
            self.assertEqual(out.count('class="sig"'), 1)
            self.assertIn('<p class="sig">— Florence</p>', out)

        with self.subTest("opening_blockquote_epigraph_is_not_signature"):
            out = body("> Quote.\n\n*— Plato*\n\n---\n\nBody paragraph.\n")
            self.assertNotIn('class="sig"', out)

        with self.subTest("opening_italic_epigraph_is_not_signature"):
            out = body("*An epigraph line.*\n\n*— Plato*\n\n---\n\nBody paragraph.\n")
            self.assertNotIn('class="sig"', out)

        with self.subTest("mid_body_blockquote_attribution_is_not_signature"):
            out = body("Opening.\n\n> A remark.\n\n*— Aristotle*\n\n---\n\nClosing.\n")
            self.assertNotIn('class="sig"', out)

        with self.subTest("closing_valediction_before_signature_keeps_sig"):
            out = body("Body paragraph.\n\n*With best wishes,*\n\n*— Florence*\n")
            self.assertEqual(out.count('class="sig"'), 1)
            self.assertIn('<p class="sig">— Florence</p>', out)

        with self.subTest("ps_ending_in_blockquote_attribution_styles_main_signature"):
            src = (
                "Body paragraph.\n\n*— Florence*\n\n---\n\n"
                "P.S. Remember:\n\n> Know thyself.\n\n*— Plato*\n"
            )
            out = body(src)
            self.assertEqual(out.count('class="sig"'), 1)
            self.assertIn('<p class="sig">— Florence</p>', out)
            self.assertNotIn('<p class="sig">— Plato</p>', out)


class AStrangersFindings(unittest.TestCase):
    """Found 2026-12-30 by a reader who had only the README."""

    def run_cli(self, *args, files=None, encoding=None):
        import tempfile
        d = Path(self.enterContext(tempfile.TemporaryDirectory())) if hasattr(self, "enterContext") else Path(tempfile.mkdtemp())
        for name, data in (files or {}).items():
            (d / name).write_bytes(data)
        env = dict(__import__("os").environ, **({"PYTHONIOENCODING": encoding} if encoding else {}))
        r = subprocess.run([sys.executable, str(Path(__file__).with_name("essay2html.py").resolve()), *args], cwd=d, capture_output=True, env=env)
        return d, r

    def test_the_source_is_never_overwritten(self):
        for args in (["s.html"], ["s.md", "-o", "s.md"], ["s.md", "-o", "./s.md"]):
            with self.subTest(args):
                d, r = self.run_cli(*args, files={args[0]: b"# Mine\n\nText.\n"})
                self.assertEqual(r.returncode, 1)
                self.assertEqual((d / args[0]).read_bytes(), b"# Mine\n\nText.\n")
                self.assertIn(b"would overwrite", r.stderr)

    def test_the_equations_are_never_overwritten_either(self):
        import os
        import tempfile
        eq, src = b'{"a": "<i>a</i>"}', b"# Mine\n\nText.\n"
        tool = str(Path(__file__).with_name("essay2html.py").resolve())
        for link in (None, os.link, os.symlink):
            with self.subTest(link), tempfile.TemporaryDirectory() as d:
                d = Path(d)
                (d / "e.json").write_bytes(eq)
                (d / "s.md").write_bytes(src)
                name = "e.json"
                if link:
                    name = "out.html"
                    try:
                        link(d / "e.json", d / name)
                    except OSError:
                        continue                     # not on this file system
                r = subprocess.run([sys.executable, tool, "s.md", "--equations", "e.json", "-o", name], cwd=d, capture_output=True)
                self.assertEqual((d / "e.json").read_bytes(), eq)
                self.assertEqual((d / "s.md").read_bytes(), src)
                self.assertEqual(r.returncode, 1)
                self.assertIn(b"would overwrite", r.stderr)

    def test_errors_are_a_sentence_and_not_a_traceback(self):
        ok = b"# T\n\nText.\n"
        for args, files in ((["s.md"], {"s.md": b"caf\xe9\n"}), (["s.md", "--equations", "none.json"], {"s.md": ok}), (["s.md", "--equations", "e.json"], {"s.md": ok, "e.json": b"{"}),
                            (["s.md", "--equations", "e.json"], {"s.md": ok, "e.json": b"[1]"}), (["s.md", "-o", "no/such/x.html"], {"s.md": ok})):
            with self.subTest(args):
                _, r = self.run_cli(*args, files=files)
                self.assertEqual(r.returncode, 1)
                self.assertNotIn(b"Traceback", r.stderr)
                self.assertTrue(r.stderr.startswith(b"essay2html: "), r.stderr)

    def test_stdout_is_utf8_on_any_console(self):
        _, r = self.run_cli("s.md", "-o", "-", files={"s.md": "# Blåbær → ∅\n".encode()}, encoding="cp1252")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Blåbær → ∅", r.stdout.decode("utf-8"))

    def test_a_byte_order_mark_is_not_text(self):
        d, r = self.run_cli("s.md", files={"s.md": b"\xef\xbb\xbf---\ndate: 2026\n---\n# Title\n\nText.\n"})
        page = (d / "s.html").read_text(encoding="utf-8")
        self.assertIn("<title>Title", page)
        self.assertNotIn("date: 2026", page)

    def test_the_page_says_its_language(self):
        self.assertIn('<html lang="en">', build("# T\n"))
        self.assertIn('<html lang="nb">', build("# T\n", lang="nb"))
        d, r = self.run_cli("s.md", "--lang", "nb", files={"s.md": b"# T\n"})
        self.assertIn('<html lang="nb">', (d / "s.html").read_text(encoding="utf-8"))

    def test_an_opening_rule_followed_by_prose_loses_nothing(self):
        out = body("---\nNote: this essay is long.\n\nIt has a first part.\n\n---\n\nAnd a second.\n")
        for words in ("this essay is long", "a first part", "a second"):
            self.assertIn(words, out)
        self.assertNotIn("draft", body("---\ntitle: X\ntags:\n  - a\n- b\n# note\nstate: draft\n---\nText.\n"))

    def test_code_in_a_list_item_keeps_its_lines(self):
        out = body("- First do this:\n  ```sh\n  one <a>\n    two\n  ```\n  and then rest.\n- Second\n")
        self.assertIn('<pre><code class="language-sh">one &lt;a&gt;\n  two</code></pre>', out)
        self.assertEqual((out.count("<ul>"), out.count("<li>")), (1, 2))
        self.assertIn("and then rest.", out)
        self.assertIn("one", body("1. Never closed:\n   ```\n   one\n"))

    def test_a_quoted_key_in_front_matter_is_not_a_sentence(self):
        for key in ('"author"', "'author'"):
            page = build(f"---\ntitle: X\n{key}: Ada\n---\n\nText.\n")
            self.assertNotIn("Ada", page)
            self.assertIn("<p>Text.</p>", page)

    def test_a_quoted_key_may_come_first(self):
        for key in ('"author": Ada', "'author': Ada", '"author":'):
            for lines in ([key, "title: X"], ["title: X", key], [key]):
                for start, end in (("", "\n"), ("\ufeff", "\r\n")):
                    source = start + end.join(["---", *lines, "---", "*By Kari*", "", "Text.", ""])
                    with self.subTest(source=source):
                        page = build(source)
                        self.assertNotIn("Ada", page)
                        self.assertNotIn(html.escape(key, quote=False), page)
                        d, r = self.run_cli("s.md", files={"s.md": source.encode()})
                        self.assertIn(f"left out lines 1-{len(lines) + 2}, front matter", r.stdout.decode())
        for prose in ('"Stop": she shouted!', '"Stop," she said.', '"A long thing": it was.'):
            with self.subTest(prose=prose):
                self.assertIn("Stop" if "Stop" in prose else "A long thing", build(f"---\n{prose}\n---\n\nText.\n"))

    def test_what_was_left_out_is_told_beside_stdout_too(self):
        source = '---\n"Stop": she whispered\n---\n\n# Båt\n'.encode()
        d, r = self.run_cli("s.md", "-o", "-", files={"s.md": source})
        self.assertEqual(r.stderr.decode().strip(), "left out lines 1-3, front matter")
        self.assertTrue(r.stdout.startswith(b"<!DOCTYPE html>") or r.stdout.startswith(b"<!doctype html>"))
        self.assertNotIn(b"left out", r.stdout)
        d, r = self.run_cli("s.md", "-o", "-", files={"s.md": "# Båt\n".encode()})
        self.assertEqual(r.stderr, b"")

    def test_the_closing_line_counts_bytes(self):
        d, r = self.run_cli("s.md", files={"s.md": "# Båt på blå sjø\n\nTekst med æøå.\n".encode()})
        said = int(re.search(r"\(([\d,]+) bytes\)", r.stdout.decode()).group(1).replace(",", ""))
        self.assertEqual(said, (d / "s.html").stat().st_size)

    def test_a_quoted_sentence_between_two_rules_stays(self):
        for line in ('"Stop": she shouted.', "'No': was it so?", '"Go home, all of you": he said'):
            with self.subTest(line):
                self.assertIn(html.escape(line, quote=False), build(f"---\nnote: this\n{line}\n---\n\nText.\n"))
        self.assertIn("Go home", build('---\nnote: this\n"Go home," she said: now.\n---\n\nText.\n'))

    def test_the_closing_line_says_what_was_left_out(self):
        # Valid settings and a quoted sentence can be the same text. Nobody can tell which it is, so it is told.
        cases = (('---\nnote: this\n"Stop": she shouted\n---\n\nText.\n', "left out lines 1-4, front matter"),
                 ("\ufeff---\r\ntitle: X\r\n---\r\n\r\nText.\r\n", "left out lines 1-3, front matter"),
                 ("---\x00\ntitle: X\n---\nText.\n", "left out lines 1-3, front matter"),
                 ("---\n\nText.\n", None), ("Text.\n", None))
        for source, told in cases:
            with self.subTest(source):
                d, r = self.run_cli("s.md", files={"s.md": source.encode("utf-8")})
                self.assertEqual(r.returncode, 0)
                self.assertIn("<p>Text.</p>", (d / "s.html").read_text(encoding="utf-8"))
                (self.assertIn if told else self.assertNotIn)(told or "left out", r.stdout.decode("utf-8"))

    def test_a_spaced_equation_in_a_line_is_told_too(self):
        told = io.StringIO()
        with redirect_stderr(told):
            page = build("So $$ a+b $$ it is.\n")
        self.assertIn("a+b (display maths needs a line of its own)", told.getvalue())
        self.assertIn("$$ a+b $$", page)

    def test_the_language_cannot_leave_its_attribute(self):
        self.assertNotIn('onload="', build("Text.\n", lang='en" onload="alert(1)'))
        self.assertIn('<html lang="nb">', build("Text.\n", lang="nb"))

    def test_a_null_character_in_the_source_is_dropped(self):
        for source in ("- \x00b0\x00\n", "- \x000\x00\n", "a \x000\x00 b\n", "- item\n\n  ```\n  \x000\x00\n  ```\n"):
            with self.subTest(source=source):
                self.assertNotIn("\x00", build(source))

    def test_an_equation_in_the_middle_of_a_line_is_told(self):
        for src in ("So $$a+b$$ it is.\n", "- so $$a+b$$ it is\n", "> so $$a+b$$ it is\n"):
            with self.subTest(src):
                err = io.StringIO()
                with redirect_stderr(err):
                    out = body(src)
                self.assertIn("a+b", out)
                self.assertIn("a line of its own", err.getvalue())
        for src in ("It cost $$ and `$$a$$` more.\n", "```\nx $$a$$ y\n```\n"):
            err = io.StringIO()
            with redirect_stderr(err):
                body(src)
            self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
