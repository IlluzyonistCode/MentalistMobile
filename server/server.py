from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import logging
from pathlib import Path

_HERE = Path(__file__).parent

if str(_HERE) not in sys.path:
	sys.path.insert(0, str(_HERE))

from aiohttp import web
from core.auth import IPWhitelist
from core.device_manager import DeviceManager
from core.session import DeviceSession

logging.basicConfig(
	level=logging.INFO,
	format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
	datefmt='%H:%M:%S'
)
log = logging.getLogger('MentalistServer')

SERVER_HOST = os.environ.get('SERVER_HOST', '0.0.0.0')
SERVER_PORT = int(os.environ.get('SERVER_PORT', 8765))
AGENT_JS_PATH = os.environ.get('AGENT_JS_PATH', str(_HERE.parent / 'agent.js'))
WHITELIST_PATH = os.environ.get('WHITELIST_PATH', str(_HERE / 'whitelist.txt'))
MAX_DEVICES = int(os.environ.get('MAX_DEVICES', 50))

device_manager = DeviceManager(max_devices=MAX_DEVICES)
whitelist = IPWhitelist(WHITELIST_PATH)
_start_time = time.time()


async def handle_device(request: web.Request) -> web.WebSocketResponse:
	client_ip = _get_client_ip(request)

	if not whitelist.is_allowed(client_ip):
		log.warning(f'Rejected: {client_ip} — not in whitelist')

		raise web.HTTPForbidden(reason='IP not in whitelist')

	ws = web.WebSocketResponse(heartbeat=30)
	device_id = f'{client_ip}:{int(time.time() * 1000)}'
	session = DeviceSession(device_id=device_id, ws=ws, client_ip=client_ip)

	await ws.prepare(request)

	if not device_manager.add(session):
		log.warning(f'Rejected {client_ip} — device limit ({MAX_DEVICES})')

		await ws.close(code=1013, message=b'Server full')

		return ws

	log.info(f'[+] Device connected: {device_id}')

	try:
		await session.run()
	except Exception as e:
		log.error(f'Session error [{device_id}]: {e}', exc_info=True)
	finally:
		device_manager.remove(device_id)
		log.info(f'[-] Device disconnected: {device_id}')

	return ws

async def handle_agent(request: web.Request) -> web.Response:
	client_ip = _get_client_ip(request)

	if not whitelist.is_allowed(client_ip):
		log.warning(f'Agent download rejected: {client_ip}')

		raise web.HTTPForbidden(reason='IP not in whitelist')

	agent_path = Path(AGENT_JS_PATH)

	if not agent_path.exists():
		log.error(f'agent.js not found: {AGENT_JS_PATH}')

		raise web.HTTPNotFound(reason='agent.js not found on server')

	content = agent_path.read_text(encoding='utf-8')

	log.info(f'agent.js → {client_ip} ({len(content):,} bytes)')

	return web.Response(
		text=content,
		content_type='application/javascript',
		headers={'Cache-Control': 'no-store', 'X-Mentalist-Version': '2.0'}
	)

async def handle_health(request: web.Request) -> web.Response:
	return web.json_response({
		'status': 'ok',
		'devices': device_manager.count(),
		'max_devices': MAX_DEVICES,
		'uptime': int(time.time() - _start_time)
	})

async def handle_admin_devices(request: web.Request) -> web.Response:
	_check_admin(request)

	return web.json_response({'devices': device_manager.list_devices()})

async def handle_whitelist_add(request: web.Request) -> web.Response:
	_check_admin(request)

	try:
		body = await request.json()

		ip = body.get('ip', '').strip()

		if not ip:
			return web.json_response({'error': 'ip required'}, status=400)

		whitelist.add(ip)

		log.info(f'Whitelist: added {ip}')

		return web.json_response({'ok': True, 'ip': ip})
	except Exception as e:
		return web.json_response({'error': str(e)}, status=400)

async def handle_whitelist_list(request: web.Request) -> web.Response:
	_check_admin(request)

	return web.json_response({'entries': whitelist.list_entries()})

def _get_client_ip(request: web.Request) -> str:
	forwarded = request.headers.get('X-Forwarded-For')

	if forwarded:
		return forwarded.split(',')[0].strip()

	return request.remote or '0.0.0.0'

def _check_admin(request: web.Request):
	admin_key = os.environ.get('ADMIN_KEY', '')

	if admin_key and request.headers.get('X-Admin-Key') != admin_key:
		raise web.HTTPUnauthorized()

def create_app() -> web.Application:
	app = web.Application()
	app.router.add_get ('/device', handle_device)
	app.router.add_get ('/agent', handle_agent)
	app.router.add_get ('/health', handle_health)
	app.router.add_get ('/admin/devices', handle_admin_devices)
	app.router.add_get ('/admin/whitelist', handle_whitelist_list)
	app.router.add_post('/admin/whitelist', handle_whitelist_add)

	return app

def main():
	log.info(f'Starting Mentalist Server on {SERVER_HOST}:{SERVER_PORT}')
	log.info(f'agent.js path : {AGENT_JS_PATH}')
	log.info(f'Whitelist     : {WHITELIST_PATH}')
	log.info(f'Max devices   : {MAX_DEVICES}')

	if not Path(AGENT_JS_PATH).exists():
		log.warning(f'agent.js NOT FOUND at {AGENT_JS_PATH} — /agent will return 404')

	app = create_app()
	web.run_app(app, host=SERVER_HOST, port=SERVER_PORT, access_log=None)


if __name__ == '__main__':
	main()
