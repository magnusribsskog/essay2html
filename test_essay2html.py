#!/usr/bin/env python3
"""Tests for essay2html. Zero dependencies: python3 test_essay2html.py

Every test under "regressions" corresponds to a bug that shipped once.
"""
from collections import Counter
from contextlib import redirect_stderr
from html.parser import HTMLParser
import io
from pathlib import Path
import re
import subprocess
import sys
import unittest

from essay2html import build, esc, inline, render, split_cells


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
