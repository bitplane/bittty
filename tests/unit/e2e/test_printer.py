"""Media Copy (MC): the printer device and the cable plugged into its port."""

import pytest

from bittty import VT220, VT420, VT510, Board, MemoryConnection, MemoryPrinter, PrinterStatus


def _term(width=6, height=3):
    board = Board(width=width, height=height)
    return board, board.parser


def _line(board, y=0):
    return board.blitter.current_page.get_line_text(y).rstrip()


def test_print_screen_dumps_the_page_to_the_sink():
    board, parser = _term()
    paper = MemoryPrinter()
    board.printer.attach(paper)
    parser.feed("HI")
    parser.feed("\x1b[0i")  # MC 0 — print screen
    assert bytes(paper.data) == b"HI\r\n\r\n\r\n"


def test_printer_controller_mode_tees_text_to_paper_not_screen():
    board, parser = _term()
    paper = MemoryPrinter()
    board.printer.attach(paper)
    parser.feed("\x1b[5i")  # MC 5 — enter printer controller mode
    parser.feed("hello")  # goes to paper
    parser.feed("\x1b[4i")  # MC 4 — exit controller mode
    parser.feed("world")  # goes to the screen
    assert bytes(paper.data) == b"hello"
    assert _line(board) == "world"


def test_auto_print_sends_each_line_as_the_cursor_leaves_it():
    board, parser = _term()
    paper = MemoryPrinter()
    board.printer.attach(paper)
    parser.feed("\x1b[?5i")  # DEC MC 5 — auto-print on
    parser.feed("AB\r\n")  # line feed prints the line being left
    parser.feed("CD\r\n")
    parser.feed("\x1b[?4i")  # auto-print off
    assert bytes(paper.data) == b"AB\r\nCD\r\n"


def test_dec_print_cursor_line():
    board, parser = _term()
    paper = MemoryPrinter()
    board.printer.attach(paper)
    parser.feed("XY")
    parser.feed("\x1b[?1i")  # DEC MC 1 — print the cursor line
    assert bytes(paper.data) == b"XY\r\n"


def test_decpff_appends_form_feed_to_page_prints_only():
    board, parser = _term()
    paper = MemoryPrinter()
    board.printer.attach(paper)
    parser.feed("XY\x1b[?18h\x1b[0i")
    assert bytes(paper.data) == b"XY\r\n\r\n\r\n\f"

    paper.data.clear()
    parser.feed("\x1b[?1i")  # cursor-line printing is not a page print
    assert bytes(paper.data) == b"XY\r\n"

    paper.data.clear()
    parser.feed("\x1b[?18l\x1b[0i")
    assert bytes(paper.data) == b"XY\r\n\r\n\r\n"


def test_decpex_selects_page_or_scrolling_region_for_ansi_print_page():
    board, parser = _term(height=4)
    paper = MemoryPrinter()
    board.printer.attach(paper)
    parser.feed("top\r\none\r\ntwo\r\nbottom")
    parser.feed("\x1b[2;3r\x1b[?19l\x1b[0i")
    assert bytes(paper.data) == b"one\r\ntwo\r\n"

    paper.data.clear()
    parser.feed("\x1b[?19h\x1b[0i")
    assert bytes(paper.data) == b"top\r\none\r\ntwo\r\nbottom\r\n"


def test_dec_composed_screen_print_ignores_decpex():
    board, parser = _term(height=4)
    paper = MemoryPrinter()
    board.printer.attach(paper)
    parser.feed("top\r\none\r\ntwo\r\nbottom")
    parser.feed("\x1b[2;3r\x1b[?19l\x1b[?10i")
    assert bytes(paper.data) == b"top\r\none\r\ntwo\r\nbottom\r\n"


def test_unattached_printer_absorbs_output_silently():
    board, parser = _term()
    parser.feed("\x1b[5i")  # controller mode with no sink attached
    parser.feed("into the void")
    parser.feed("\x1b[4i")
    assert _line(board) == ""  # nothing reached the screen, and nothing raised


def test_ris_clears_printer_modes_but_keeps_the_sink():
    board, parser = _term()
    paper = MemoryPrinter()
    board.printer.attach(paper)
    parser.feed("\x1b[5i")  # controller mode on
    parser.feed("\x1bc")  # RIS
    assert board.printer.controller_mode is False
    assert board.printer.print_form_feed is False
    assert board.printer.print_extent is False
    assert board.printer.port.connection is paper  # the cable survives a reset


def test_raw_controller_mode_preserves_bytes_and_filters_flow_control():
    board, _ = _term(width=20)
    printer = MemoryPrinter()
    board.printer.attach(printer)

    board.feed_host_data(b"screen\x1b[5i\xff\x00raw\x11\x13\x1b[4iafter")

    assert bytes(printer.data) == b"\xff\x00raw"
    assert board.capture_text() == "screenafter"


def test_controller_sequences_can_be_split_at_every_byte():
    board, _ = _term(width=20)
    printer = MemoryPrinter()
    board.printer.attach(printer)
    data = b"A\x1b[5iprint me\x1b[4iB"

    for byte in data:
        board.feed_host_data(bytes((byte,)))

    assert bytes(printer.data) == b"print me"
    assert board.capture_text() == "AB"


def test_normal_host_utf8_is_incrementally_decoded_around_raw_router():
    board, _ = _term(width=20)
    encoded = "A\N{BALLOT X}B".encode()

    for byte in encoded:
        board.feed_host_data(bytes((byte,)))

    assert board.capture_text() == "A\N{BALLOT X}B"


def test_eight_bit_csi_and_multiple_controller_transitions():
    """The host line is UTF-8, so an eight-bit CSI arrives as U+009B."""
    board, _ = _term(width=20)
    printer = MemoryPrinter()
    board.printer.attach(printer)

    board.feed_host_data("A\x9b5ione\x9b4iB\x1b[5itwo\x1b[4iC".encode())

    assert bytes(printer.data) == b"onetwo"
    assert board.capture_text() == "ABC"


def test_a_utf8_continuation_byte_is_not_an_eight_bit_csi():
    """Û is C3 9B: its second byte is the raw CSI byte, but it is not a control."""
    board, _ = _term(width=20)
    printer = MemoryPrinter()
    board.printer.attach(printer)

    board.feed_host_data("AÛ5iB".encode())

    assert board.printer.controller_mode is False
    assert bytes(printer.data) == b""
    assert board.capture_text() == "AÛ5iB"


def test_controller_mode_forwards_escape_sequences_without_answering_them():
    board, _ = _term()
    printer = MemoryPrinter()
    host = MemoryConnection()
    board.printer.attach(printer)
    board.host.attach(host)

    board.feed_host_data(b"\x1b[5i\x1b[?15n\x1b[31mraw\x1b[4i")

    assert bytes(printer.data) == b"\x1b[?15n\x1b[31mraw"
    assert host.data == []


def test_printer_status_dsr_and_detached_status():
    board, parser = _term()
    host = MemoryConnection()
    board.host.attach(host)

    parser.feed("\x1b[?15n")
    assert host.data[-1] == "\x1b[?13n"

    printer = MemoryPrinter(status=PrinterStatus.BUSY)
    board.printer.attach(printer)
    parser.feed("\x1b[?15n")
    assert host.data[-1] == "\x1b[?18n"


def test_printer_to_host_modes_and_filtering():
    board, parser = _term()
    host = MemoryConnection()
    board.host.attach(host)

    board.printer.receive_bytes(b"ignored")
    parser.feed("\x1b[6i")
    board.printer.receive_bytes(b"A\x00\x11\x13B")
    parser.feed("\x1b[7i")
    board.printer.receive_bytes(b"ignored")
    parser.feed("\x1b[?9i")
    board.printer.receive_bytes(b"C")
    parser.feed("\x1b[?8i")

    assert host.data == [b"A\x00B", b"C"]


def test_mc2_sends_composed_screen_data_to_host():
    board, parser = _term()
    host = MemoryConnection()
    board.host.attach(host)
    parser.feed("hello\x1b[2i")
    assert host.data[-1] == b"hello\r\n\r\n\r\n"


def test_controller_entry_cancels_auto_print():
    board, _ = _term()
    board.printer.auto_print = True
    board.feed_host_data(b"\x1b[5i")
    assert board.printer.auto_print is False


def test_auto_print_preserves_the_triggering_control_and_wrap_uses_lf():
    board, parser = _term(width=3, height=3)
    printer = MemoryPrinter()
    board.printer.attach(printer)
    parser.feed("\x1b[?5iAB\r\x0bCD\r\x0cXYZQ")
    assert bytes(printer.data) == b"AB\r\x0bCD\r\x0cXYZ\r\n"


def test_composed_output_encoding_is_configurable():
    board, parser = _term()
    printer = MemoryPrinter()
    board.printer.attach(printer, encoding="utf-16-le")
    parser.feed("\N{BALLOT X}\x1b[?1i")
    assert bytes(printer.data) == "\N{BALLOT X}\r\n".encode("utf-16-le")


def _vt100_mode():
    board = Board(width=20, height=3, model=VT220)
    printer = MemoryPrinter()
    board.printer.attach(printer)
    board.feed_host_data(b'\x1b[61"p')
    return board, printer


def test_vt100_mode_has_no_eight_bit_csi_to_enter_controller_mode():
    """VT100 mode sets the 8th bit of all received characters to 0 (VT220 RM table 4-3), so U+009B
    is ESC, and ESC 5 i is not MC."""
    board, printer = _vt100_mode()
    board.feed_host_data("\u009b5iA".encode())
    assert board.printer.controller_mode is False
    assert bytes(printer.data) == b""
    assert board.capture_text() == "iA"


def test_vt100_mode_sets_the_8th_bit_of_controller_data_to_zero():
    """All received characters, those for the printer too. U+009B is ESC there as well, so the
    8-bit MC 4 doesn't leave the mode; characters past U+00FF are none of DEC's and stay."""
    board, printer = _vt100_mode()
    data = "\x1b[5i\u00e4\u009b4i\u4e00\x1b[4iB".encode()
    for byte in data:  # ä is two bytes, and may come apart
        board.feed_host_data(bytes((byte,)))
    assert bytes(printer.data) == b"d\x1b4i" + "\u4e00".encode()
    assert board.capture_text() == "B"


@pytest.mark.parametrize(
    ("model", "level", "busy", "assigned"),
    [
        (VT510, "64", "18", "19"),
        (VT510, "61", "11", "13"),  # not ready, and no printer
        (VT420, "61", "18", "19"),  # its guide doesn't say
    ],
)
def test_what_vt100_mode_says_of_a_printer_the_other_session_has(model, level, busy, assigned):
    """VT510 RM, DSR-PP: for printer busy "In VT Level 1, the terminal sends the printer not ready
    sequence", and for printer assigned to the other session "In VT100 mode, the terminal sends the
    no printer sequence"."""
    replies = []
    for status in (PrinterStatus.BUSY, PrinterStatus.ASSIGNED):
        board = Board(width=20, height=3, model=model)
        host = MemoryConnection()
        board.host.attach(host)
        board.printer.attach(MemoryPrinter(status=status))
        board.feed_host_data(f'\x1b[{level};1"p\x1b[?15n'.encode())
        replies.append(host.text)
    reset = "\x13\x11" if model is VT510 else ""  # its change of level is a RIS, with XOFF and XON
    assert replies == [f"{reset}\x1b[?{busy}n", f"{reset}\x1b[?{assigned}n"]
