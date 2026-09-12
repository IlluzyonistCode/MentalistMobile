from __future__ import annotations

import asyncio
import json
import sys
import time
import logging
from aiohttp import web, WSMsgType
from pathlib import Path

log = logging.getLogger('session')

_SERVER_DIR = Path(__file__).parent.parent

if str(_SERVER_DIR) not in sys.path:
	sys.path.insert(0, str(_SERVER_DIR))


class DeviceSession:
	def __init__(self, device_id: str, ws: web.WebSocketResponse, client_ip: str):
		self.device_id = device_id
		self.ws = ws
		self.client_ip = client_ip
		self.connected_at = time.time()
		self.last_seen = time.time()

		try:
			from core.backend import SessionBackend
		except ImportError:
			from backend import SessionBackend

		self.backend = SessionBackend()

		self._send_queue: asyncio.Queue = asyncio.Queue(maxsize=500)

		self._running = True

	async def run(self):
		await asyncio.gather(self._recv_loop(), self._send_loop())

	async def _recv_loop(self):
		async for msg in self.ws:
			self.last_seen = time.time()

			if msg.type == WSMsgType.TEXT:
				await self._handle_message(msg.data)

			elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE):
				break

		self._running = False

		try:
			self._send_queue.put_nowait(None)
		except asyncio.QueueFull:
			pass

	async def _send_loop(self):
		while self._running:
			try:
				item = await asyncio.wait_for(self._send_queue.get(), timeout=1.0)

				if item is None:
					break

				if not self.ws.closed:
					await self.ws.send_str(item)
			except asyncio.TimeoutError:
				continue
			except Exception as e:
				log.error(f'[{self.device_id}] Send error: {e}')

				break

	async def _handle_message(self, raw: str):
		try:
			payload = json.loads(raw)
		except json.JSONDecodeError:
			log.warning(f'[{self.device_id}] Invalid JSON: {raw[:80]}')

			return

		t = payload.get('type')

		if t == 'ping':
			await self._send({'type': 'pong'})

		elif t == 'ws_message':
			await self._on_ws_message(payload)

		elif t == 'auth':
			await self._on_auth(payload)

		elif t == 'command':
			await self._on_command(payload)

		elif t == 'predict_req':
			await self._on_predict()

		elif t == 'request_bot_key':
			await self._on_request_bot_key()

		elif t == 'log':
			log.info(f'[{self.device_id}] Agent: {payload.get("message", "")}')

		else:
			log.debug(f'[{self.device_id}] Unknown type: {t}')

	async def _on_ws_message(self, payload: dict):
		direction = payload.get('direction', '')
		data = payload.get('data', '')
		data_type = payload.get('dataType', 'String')

		if data_type != 'String' or not isinstance(data, str):
			return

		loop = asyncio.get_event_loop()

		try:
			await loop.run_in_executor(None, self.backend.process_ws, direction, data)
		except Exception as e:
			log.error(f'[{self.device_id}] process_ws error: {e}')

			return

		await self._push_view_data()

	async def _on_auth(self, payload: dict):
		bearer = payload.get('bearer')
		cfjwt = payload.get('cfjwt')

		if bearer or cfjwt:
			self.backend.set_auth(bearer, cfjwt)

			log.info(f'[{self.device_id}] Auth: ***{(bearer or "")[-8:]}')

			await self._on_request_bot_key()

	async def _on_command(self, payload: dict):
		cmd = payload.get('data', '') or payload.get('text', '')

		if not cmd:
			return

		loop = asyncio.get_event_loop()

		try:
			result = await loop.run_in_executor(None, self.backend.process_command, cmd)

			if isinstance(result, str):
				await self._send({'type': 'error', 'message': result})
		except Exception as e:
			await self._send({'type': 'error', 'message': str(e)})

		await self._push_view_data()

	async def _on_predict(self):
		loop = asyncio.get_event_loop()

		try:
			result = await loop.run_in_executor(None, self.backend.predict)

			await self._send({'type': 'predict', 'result': result})
		except Exception as e:
			await self._send({'type': 'predict', 'result': f'Error: {e}'})

	async def _on_request_bot_key(self):
		key = self.backend.get_bot_api_key()

		if key:
			await self._send({'type': 'bot_api_key', 'key': key})

	async def _push_view_data(self):
		loop = asyncio.get_event_loop()

		try:
			data = await loop.run_in_executor(None, self.backend.build_view_data)

			await self._send({'type': 'view_data', 'payload': data})
		except Exception as e:
			log.error(f'[{self.device_id}] build_view_data error: {e}')

	async def _send(self, obj: dict):
		if self.ws.closed:
			return
		
		try:
			self._send_queue.put_nowait(json.dumps(obj, ensure_ascii=False))
		except asyncio.QueueFull:
			log.warning(f'[{self.device_id}] Send queue full')

	def info(self) -> dict:
		return {
			'device_id': self.device_id,
			'client_ip': self.client_ip,
			'connected_at': self.connected_at,
			'last_seen': self.last_seen,
			'uptime': int(time.time() - self.connected_at)
		}
