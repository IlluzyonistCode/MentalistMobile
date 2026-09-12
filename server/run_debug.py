from __future__ import annotations

import frida
import frida_tools
import threading
import json
import os
import sys
import time
import traceback
from pathlib import Path
from colorama import Fore, Style, init

_HERE = Path(__file__).parent

if str(_HERE) not in sys.path:
	sys.path.insert(0, str(_HERE))

import config
from backend import Backend
from debug_bridge import DebugBridge
from utils import (
	banner,
	build_final_script,
	create_message_queue_wrapper,
	get_time,
	load_script,
	wrap_user_script
)

init(autoreset=True)


def main():
	try:
		banner()

		print(f'{get_time()} {Fore.WHITE}Waiting for device connection...{Style.RESET_ALL}', flush=True)

		device_serial = os.environ.get('DEVICE_SERIAL') or getattr(config, 'DEVICE_SERIAL', None)

		if device_serial:
			try:
				device = frida.get_device(device_serial)
			except:
				device = frida.get_usb_device(timeout=10)

		else:
			try:
				device = frida.get_usb_device(timeout=10)
			except:
				devices = frida.enumerate_devices()

				if not devices:
					raise Exception('No devices found')

				device = devices[0]

		print(f'{get_time()} {Fore.GREEN}Device connected: {device.name}{Style.RESET_ALL}', flush=True)
		print(f'{get_time()} {Fore.YELLOW}Loading Frida Java bridge...{Style.RESET_ALL}', flush=True)

		try:
			java_bridge_path = os.path.join(os.path.dirname(frida_tools.__file__), 'bridges', 'java.js')

			with open(java_bridge_path, 'r', encoding='utf-8') as f:
				java_s = f.read()

			java_s += '\n\nObject.defineProperty(globalThis, "Java", { value: bridge });'

			print(f'{get_time()} {Fore.GREEN}Java bridge loaded.{Style.RESET_ALL}', flush=True)
		except Exception as e:
			print(f'{get_time()} {Fore.RED}CRITICAL: Java bridge failed: {e}{Style.RESET_ALL}', flush=True)

			sys.exit(1)

		print(f'{get_time()} {Fore.CYAN}Initializing backend...{Style.RESET_ALL}', flush=True)

		backend = Backend()

		print(f'{get_time()} {Fore.GREEN}Backend initialized.{Style.RESET_ALL}', flush=True)

		agent_path = os.environ.get('AGENT_JS_PATH') or getattr(config, 'JS_SCRIPT_PATH', str(_HERE.parent / 'agent.js'))

		print(f'{get_time()} {Fore.YELLOW}Loading agent: {agent_path}...{Style.RESET_ALL}', flush=True)

		agent_raw == load_script(agent_path)
		agent_wrapped = wrap_user_script(agent_path, agent_raw)
		mq_wrapper = create_message_queue_wrapper()
		final_code = build_final_script([java_s, mq_wrapper, agent_wrapped])

		print(f'{get_time()} {Fore.GREEN}Agent bundled.{Style.RESET_ALL}', flush=True)

		package = os.environ.get('PACKAGE_NAME') or getattr(config, 'PACKAGE_NAME', 'com.mentalist.mobile')

		print(f'{get_time()} {Fore.WHITE}Attaching to {package}...{Style.RESET_ALL}', flush=True)
		print(f'{get_time()} {Fore.YELLOW}=== PLEASE LAUNCH THE GAME ON YOUR PHONE ==={Style.RESET_ALL}', flush=True)

		session = None

		while session is None:
			try:
				session = device.attach(package)
			except frida.ProcessNotFoundError:
				time.sleep(1)
			except Exception as e:
				print(f'{get_time()} {Fore.RED}Connection error: {e}{Style.RESET_ALL}', flush=True)

				time.sleep(1)

		print(f'{get_time()} {Fore.GREEN}Attached!{Style.RESET_ALL}', flush=True)

		bridge = DebugBridge(backend=backend)
		script = session.create_script(final_code)
		script.on('message', bridge.on_message)
		script.load()
		bridge.script = script

		bot_keys = getattr(backend.tracker, 'API_KEYS', [])

		if bot_keys:
			for attempt in range(10):
				try:
					script.exports_sync.setbotapikey(bot_keys[0])
					
					print(f'{get_time()} {Fore.GREEN}Bot API key pushed (attempt {attempt + 1}).{Style.RESET_ALL}', flush=True)
					
					break
				except:
					time.sleep(0.3)

		print(f'{get_time()} {Fore.GREEN}Injection successful. Agent running.{Style.RESET_ALL}', flush=True)

		shutdown_event = threading.Event()

		def poll():
			print(f'{get_time()} {Fore.CYAN}[Poller] RPC polling thread started...{Style.RESET_ALL}', flush=True)
			
			time.sleep(0.5)
			
			while not shutdown_event.is_set():
				try:
					messages_json = script.exports_sync.getqueuedmessages()
					
					if messages_json:
						for msg_str in json.loads(messages_json):
							try:
								bridge.on_message({'type': 'send', 'payload': json.loads(msg_str)}, None)
							except Exception as e:
								print(f'{get_time()} {Fore.RED}[Poller] {e}{Style.RESET_ALL}', flush=True)
				except Exception as e:
					err = str(e).lower()
					
					if 'destroyed' in err or 'detached' in err:
						print(f'\n{get_time()} {Fore.RED}[Poller] Connection lost.{Style.RESET_ALL}', flush=True)
						
						shutdown_event.set()
						
						break

				shutdown_event.wait(0.1)

			print(f'{get_time()} {Fore.CYAN}[Poller] Stopped.{Style.RESET_ALL}', flush=True)

		threading.Thread(target=poll, daemon=True, name='RPC-Poller').start()

		print(f'{get_time()} {Fore.GREEN}[Poller] RPC polling thread started...{Style.RESET_ALL}', flush=True)
		print(f'{get_time()} {Fore.GREEN}--- Script running. Press Enter to exit. ---{Style.RESET_ALL}', flush=True)

		try:
			input()
		except (KeyboardInterrupt, EOFError):
			pass
	except KeyboardInterrupt:
		pass
	except Exception as e:
		print(f'{get_time()} {Fore.RED}Error: {e}{Style.RESET_ALL}', flush=True)

		traceback.print_exc()
	finally:
		try:
			session.detach()
		except:
			pass


if __name__ == '__main__':
	main()
