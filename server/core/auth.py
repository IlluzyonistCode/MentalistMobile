from __future__ import annotations

import threading
import ipaddress
import logging
from pathlib import Path

log = logging.getLogger('auth')

_ALWAYS_ALLOWED = {'127.0.0.1', '::1', 'localhost'}


class IPWhitelist:
	def __init__(self, path: str):
		self._path = Path(path)
		self._lock = threading.RLock()
		self._entries = []
		self._allow_all = False
		self._load()

	def is_allowed(self, ip: str) -> bool:
		if ip in _ALWAYS_ALLOWED:
			return True

		with self._lock:
			if self._allow_all:
				return True

			try:
				addr = ipaddress.ip_address(ip)
			except ValueError:
				return False

			for entry in self._entries:
				if isinstance(entry, str):
					if entry == ip:
						return True
				else:
					try:
						if addr in entry:
							return True
					except TypeError:
						pass

		return False

	def add(self, ip_or_cidr: str):
		with self._lock:
			self._parse_and_append(ip_or_cidr.strip())
			self._save()

	def remove(self, ip_or_cidr: str):
		with self._lock:
			self._entries = [e for e in self._entries if str(e) != ip_or_cidr]
			self._save()

	def reload(self):
		self._load()

	def list_entries(self) -> list:
		with self._lock:
			return [str(e) for e in self._entries]

	def _load(self):
		with self._lock:
			self._entries = []
			self._allow_all = False

			if not self._path.exists():
				log.warning(
					f'Whitelist not found: {self._path}. '
					f'Creating empty file. Add IPs to allow connections.'
				)
				
				self._path.parent.mkdir(parents=True, exist_ok=True)
				self._path.write_text(
					'# Mentalist Server IP Whitelist\n'
					'# Add allowed IPs below, one per line\n'
					'# Use * to allow all (debug only!)\n',
					encoding='utf-8'
				)

				return

			for raw in self._path.read_text(encoding='utf-8').splitlines():
				line = raw.strip()

				if not line or line.startswith('#'):
					continue

				if line == '*':
					self._allow_all = True

					log.warning('Whitelist: ALLOW ALL (*) — disable in production!')

					return

				self._parse_and_append(line)

			log.info(f'Whitelist: {len(self._entries)} entries from {self._path.name}')

	def _parse_and_append(self, value: str):
		if '/' in value:
			try:
				self._entries.append(ipaddress.ip_network(value, strict=False))
			except ValueError:
				log.warning(f'Invalid CIDR: {value}')

		else:
			try:
				ipaddress.ip_address(value)

				self._entries.append(value)
			except ValueError:
				log.warning(f'Invalid IP: {value}')

	def _save(self):
		lines = ['# Mentalist Server IP Whitelist', '']
		lines += [str(e) for e in self._entries]

		self._path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
