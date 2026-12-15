"""Unit tests for JSON-RPC 2.0 parsing and serialization."""

from __future__ import annotations

import json
import unittest
from unittest import mock

from simplemcp.exceptions import JSONRPCError
from simplemcp.jsonrpc import (
    INVALID_PARAMS,
    INVALID_REQUEST,
    PARSE_ERROR,
    JSONRPCNotification,
    JSONRPCRequest,
    make_error,
    make_result,
    parse_message,
    serialize_message,
)


class TestJSONRPC(unittest.TestCase):
    def test_parse_valid_request_with_int_id(self) -> None:
        raw = '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"x":1}}'

        msg = parse_message(raw)

        self.assertEqual(msg, JSONRPCRequest(id=1, method="ping", params={"x": 1}))

    def test_parse_valid_request_with_str_id_and_no_params(self) -> None:
        raw = '{"jsonrpc":"2.0","id":"abc","method":"tools/list"}'

        msg = parse_message(raw)

        self.assertEqual(msg, JSONRPCRequest(id="abc", method="tools/list", params=None))

    def test_parse_valid_notification(self) -> None:
        raw = '{"jsonrpc":"2.0","method":"notifications/initialized"}'

        msg = parse_message(raw)

        self.assertEqual(
            msg,
            JSONRPCNotification(method="notifications/initialized", params=None),
        )

    def test_parse_invalid_json_raises_parse_error(self) -> None:
        raw = "{broken json"

        with self.assertRaises(JSONRPCError) as ctx:
            parse_message(raw)

        self.assertEqual(ctx.exception.code, PARSE_ERROR)
        self.assertIsNone(ctx.exception.request_id)

    def test_parse_oversized_integer_raises_parse_error(self) -> None:
        raw = '{"jsonrpc":"2.0","id":' + ("9" * 5000) + ',"method":"ping"}'

        with self.assertRaises(JSONRPCError) as ctx:
            parse_message(raw)

        self.assertEqual(ctx.exception.code, PARSE_ERROR)
        self.assertIsNone(ctx.exception.request_id)

    def test_parse_deeply_nested_json_raises_parse_error(self) -> None:
        raw = '{"jsonrpc":"2.0","id":1,"method":"ping"}'

        with mock.patch("simplemcp.jsonrpc.json.loads", side_effect=RecursionError("max depth")):
            with self.assertRaises(JSONRPCError) as ctx:
                parse_message(raw)

        self.assertEqual(ctx.exception.code, PARSE_ERROR)
        self.assertIsNone(ctx.exception.request_id)

    def test_parse_non_object_raises_invalid_request(self) -> None:
        raw = "[1, 2, 3]"

        with self.assertRaises(JSONRPCError) as ctx:
            parse_message(raw)

        self.assertEqual(ctx.exception.code, INVALID_REQUEST)
        self.assertIsNone(ctx.exception.request_id)

    def test_parse_rejects_bool_id(self) -> None:
        raw = '{"jsonrpc":"2.0","id":true,"method":"ping"}'

        with self.assertRaises(JSONRPCError) as ctx:
            parse_message(raw)

        self.assertEqual(ctx.exception.code, INVALID_REQUEST)
        self.assertIsNone(ctx.exception.request_id)

    def test_parse_rejects_null_id(self) -> None:
        raw = '{"jsonrpc":"2.0","id":null,"method":"ping"}'

        with self.assertRaises(JSONRPCError) as ctx:
            parse_message(raw)

        self.assertEqual(ctx.exception.code, INVALID_REQUEST)
        self.assertIsNone(ctx.exception.request_id)

    def test_parse_wrong_version_preserves_request_id(self) -> None:
        raw = '{"jsonrpc":"1.0","id":7,"method":"ping"}'

        with self.assertRaises(JSONRPCError) as ctx:
            parse_message(raw)

        self.assertEqual(ctx.exception.code, INVALID_REQUEST)
        self.assertEqual(ctx.exception.request_id, 7)

    def test_parse_missing_method_raises_invalid_request(self) -> None:
        raw = '{"jsonrpc":"2.0","id":3}'

        with self.assertRaises(JSONRPCError) as ctx:
            parse_message(raw)

        self.assertEqual(ctx.exception.code, INVALID_REQUEST)
        self.assertEqual(ctx.exception.request_id, 3)

    def test_parse_empty_method_raises_invalid_request(self) -> None:
        raw = '{"jsonrpc":"2.0","id":5,"method":""}'

        with self.assertRaises(JSONRPCError) as ctx:
            parse_message(raw)

        self.assertEqual(ctx.exception.code, INVALID_REQUEST)
        self.assertEqual(ctx.exception.request_id, 5)

    def test_parse_non_object_params_raises_invalid_params(self) -> None:
        raw = '{"jsonrpc":"2.0","id":4,"method":"tools/call","params":[1,2]}'

        with self.assertRaises(JSONRPCError) as ctx:
            parse_message(raw)

        self.assertEqual(ctx.exception.code, INVALID_PARAMS)
        self.assertEqual(ctx.exception.request_id, 4)

    def test_serialize_message_produces_single_line_unicode_json(self) -> None:
        payload = make_result(1, {"text": "Привет\nмир"})

        raw = serialize_message(payload)

        self.assertNotIn("\n", raw)
        self.assertEqual(json.loads(raw), payload)

    def test_serialize_message_escapes_unpaired_surrogates_for_utf8(self) -> None:
        payload = make_result("\ud800", {"text": "bad\udfff"})

        raw = serialize_message(payload)

        encoded = raw.encode("utf-8")
        self.assertNotIn("\n", raw)
        self.assertEqual(json.loads(encoded.decode("utf-8")), payload)

    def test_serialize_message_rejects_non_finite_floats(self) -> None:
        cases = [float("nan"), float("inf"), float("-inf")]

        for value in cases:
            with self.subTest(value=value):
                payload = make_result(1, {"value": value})

                with self.assertRaises(ValueError):
                    serialize_message(payload)

    def test_make_error_omits_data_when_none(self) -> None:
        request_id = 1

        err = make_error(request_id, INVALID_PARAMS, "bad")

        self.assertEqual(err["id"], 1)
        self.assertEqual(err["error"], {"code": INVALID_PARAMS, "message": "bad"})

    def test_make_error_includes_data_when_provided(self) -> None:
        extra = {"line": 1}

        err = make_error(None, PARSE_ERROR, "parse", data=extra)

        self.assertIsNone(err["id"])
        self.assertEqual(err["error"]["data"], {"line": 1})


if __name__ == "__main__":
    unittest.main()
