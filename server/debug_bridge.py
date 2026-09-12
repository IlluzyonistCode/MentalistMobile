from __future__ import annotations

import json
import sys
import traceback
import logging
from pathlib import Path

from colorama import Fore, Style

_HERE = Path(__file__).parent
if str(_HERE) not in sys.path:
	sys.path.insert(0, str(_HERE))

from utils import get_time, _parse_socketio

log = logging.getLogger('debug_bridge')


class DebugBridge:
	def __init__(self, backend):
		self.backend = backend
		self.script = None

	def on_message(self, message: dict, data):
		time_str = get_time()

		try:
			if message['type'] == 'send':
				self._handle_payload(message['payload'], time_str)

			elif message['type'] == 'error':
				print(f'{time_str} {Fore.RED}[Frida Error] {message.get("description", "")}{Style.RESET_ALL}', flush=True)
				print(f'{time_str} {Fore.RED}[Stack] {message.get("stack", "")}{Style.RESET_ALL}', flush=True)
		except Exception as e:
			print(f'{time_str} {Fore.RED}[Bridge Error] {e}{Style.RESET_ALL}', flush=True)

			traceback.print_exc()

	def _handle_payload(self, payload, time_str: str):
		if isinstance(payload, str):
			try:
				payload = json.loads(payload)
			except json.JSONDecodeError:
				print(f'{time_str} {Fore.WHITE}[Frida Raw] {payload}{Style.RESET_ALL}', flush=True)

				return

		ptype = payload.get('type')

		if ptype == 'log':
			print(f'{time_str} {Fore.YELLOW}[Frida Log] {payload.get("message")}{Style.RESET_ALL}', flush=True)

		elif ptype == 'ws_message':
			self._handle_ws_message(payload, time_str)

		elif ptype == 'command':
			self._handle_command(payload, time_str)

		elif ptype == 'predict_request':
			self._handle_predict(time_str)

		elif ptype == 'auth':
			print(f'{time_str} {Fore.CYAN}[Frida Agent] {payload}{Style.RESET_ALL}', flush=True)

		elif ptype == 'http_headers':
			self._handle_http_headers(payload, time_str)

		elif ptype in ('ws_connection', 'http_request'):
			print(f'{time_str} {Fore.CYAN}[Frida Agent] {payload}{Style.RESET_ALL}', flush=True)

		else:
			print(f'{time_str} {Fore.WHITE}[Frida Agent] {payload}{Style.RESET_ALL}', flush=True)

	def _handle_ws_message(self, payload: dict, time_str: str):
		direction = payload.get('direction', '')
		data = payload.get('data', '')
		data_type = payload.get('dataType', 'String')

		if data_type == 'String' and isinstance(data, str):
			msg_type_map = {
				'0': 'CONNECT',
				'1': 'DISCONNECT',
				'2': 'PING',
				'3': 'PONG',
				'40': 'NAMESPACE_CONNECT',
				'41': 'NAMESPACE_DISCONNECT',
				'42': 'EVENT',
				'43': 'ACK'
			}
			prefix = data[:2] if len(data) >= 2 else data[:1]
			msg_type = msg_type_map.get(prefix) or msg_type_map.get(data[:1], 'UNKNOWN')
			color = Fore.CYAN if direction == 'INBOUND' else Fore.MAGENTA
			label = f'WS IN:{msg_type}' if direction == 'INBOUND' else f'WS OUT:{msg_type}'

			print(f'{time_str} {color}[{label}] {data[:200]}{Style.RESET_ALL}', flush=True)

			if msg_type == 'EVENT':
				evt, p = _parse_socketio(data)

				if evt:
					print(f'{time_str} {Fore.GREEN}[WS Event] {evt}{Style.RESET_ALL}', flush=True)

		try:
			if data_type == 'String' and isinstance(data, str):
				self.backend.process_ws(direction, data)
				self._push_view_data(time_str)
		except Exception as e:
			print(f'{time_str} {Fore.RED}[Backend WS Error] {e}{Style.RESET_ALL}', flush=True)

	def _handle_command(self, payload: dict, time_str: str):
		cmd = payload.get('data', '') or payload.get('text', '')

		if not cmd:
			return

		try:
			result = self.backend.process_command(cmd)

			if isinstance(result, str) and self.script:
				self.script.exports_sync.seterror(result)

			self._push_view_data(time_str)
		except Exception as e:
			print(f'{time_str} {Fore.RED}[Cmd Error] {e}{Style.RESET_ALL}', flush=True)

	def _handle_predict(self, time_str: str):
		try:
			result = self.backend.predict()

			if self.script:
				self.script.exports_sync.setpredictresult(result)
		except Exception as e:
			print(f'{time_str} {Fore.RED}[Predict Error] {e}{Style.RESET_ALL}', flush=True)

	def _handle_http_headers(self, payload: dict, time_str: str):
		try:
			headers = payload.get('headers', {})
			bearer = cfjwt = None
			auth = headers.get('Authorization') or headers.get('authorization', '')

			if auth.startswith('Bearer '):
				bearer = auth.split(' ', 1)[1]

			for key in ('Cf-Jwt', 'cf-jwt', 'CF-JWT'):
				if key in headers:
					cfjwt = headers[key]

					break

			if bearer or cfjwt:
				self.backend.set_auth(bearer, cfjwt)

				if bearer:
					print(f'{time_str} {Fore.CYAN}[Auth] Bearer ***{bearer[-8:]}{Style.RESET_ALL}', flush=True)
		except Exception as e:
			print(f'{time_str} {Fore.RED}[Auth Error] {e}{Style.RESET_ALL}', flush=True)

	def _push_view_data(self, time_str: str):
		if not self.script:
			return

		try:
			data = self.backend.build_view_data()
			
			self.script.exports_sync.setviewdata(json.dumps(data))
		except Exception as e:
			print(f'{time_str} {Fore.RED}[Render Error] {e}{Style.RESET_ALL}', flush=True)
