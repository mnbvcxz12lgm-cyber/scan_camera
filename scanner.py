#!/usr/bin/env python3
"""IoT Camera Security Scanner Framework."""

import logging
import re
import socket
import ssl
import json
import requests
import urllib3
from dataclasses import dataclass
from typing import Optional, Dict, List
from abc import ABC, abstractmethod
from datetime import datetime

from config import ScanConfig, load_scan

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

logger = logging.getLogger(__name__)


@dataclass
class ScanResult:
    """Single port scan result."""
    port: int
    service: str
    status: str
    banner: Optional[str] = None
    version: Optional[str] = None
    vulnerabilities: List[str] = None
    raw_response: Optional[bytes] = None

    def __post_init__(self):
        if self.vulnerabilities is None:
            self.vulnerabilities = []


class BaseScanner(ABC):
    """Scanner base class."""

    def __init__(self, target: str, port: int, timeout: int = 5):
        self.target = target
        self.port = port
        self.timeout = timeout
        self.result = ScanResult(port=port, service=self.get_service_name(), status="unknown")

    @abstractmethod
    def get_service_name(self) -> str:
        pass

    @abstractmethod
    def scan(self) -> ScanResult:
        pass

    def _test_rtsp_path(self, path: str) -> bool:
        """Test whether an RTSP path responds (200 or 401)."""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2)
            sock.connect((self.target, self.port))
            request = f"OPTIONS rtsp://{self.target}:{self.port}{path} RTSP/1.0\r\nCSeq: 1\r\n\r\n"
            sock.send(request.encode())
            response = sock.recv(1024)
            sock.close()
            return b"200 OK" in response or b"401" in response
        except Exception:
            return False


class HTTPScanner(BaseScanner):
    """HTTP/HTTPS scanner."""

    def __init__(self, target: str, port: int, use_ssl: bool = False):
        self.use_ssl = use_ssl
        self.protocol = "https" if use_ssl else "http"
        super().__init__(target, port)

    def get_service_name(self) -> str:
        return self.protocol

    def scan(self) -> ScanResult:
        urls_to_try = [
            f"{self.protocol}://{self.target}:{self.port}/",
            f"{self.protocol}://{self.target}:{self.port}/login",
            f"{self.protocol}://{self.target}:{self.port}/api",
            f"{self.protocol}://{self.target}:{self.port}/cgi-bin",
            f"{self.protocol}://{self.target}:{self.port}/onvif",
            f"{self.protocol}://{self.target}:{self.port}/device",
        ]

        findings = []
        for url in urls_to_try:
            try:
                resp = requests.get(
                    url,
                    timeout=self.timeout,
                    verify=False,
                    allow_redirects=True,
                    headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.0'},
                )

                server = resp.headers.get('Server', 'Unknown')
                title = self._extract_title(resp.text)
                finding = {
                    'url': url,
                    'status_code': resp.status_code,
                    'server': server,
                    'title': title,
                    'content_type': resp.headers.get('Content-Type'),
                    'auth_required': resp.status_code == 401 or 'WWW-Authenticate' in resp.headers,
                }
                findings.append(finding)

                if any(x in resp.headers.get('Server', '').lower() for x in ['nginx', 'apache', 'lighttpd']):
                    self.result.version = resp.headers['Server']
            except requests.exceptions.RequestException:
                continue

        self.result.status = "open"
        self.result.banner = json.dumps(findings, indent=2, ensure_ascii=False)
        return self.result

    def _extract_title(self, html: str) -> Optional[str]:
        match = re.search(r'<title>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
        return match.group(1).strip() if match else None


class RTSPScanner(BaseScanner):
    """RTSP scanner (port 554)."""

    COMMON_PATHS = [
        "/live/ch00_0", "/live/ch01_0", "/stream1", "/stream2",
        "/video1", "/video2", "/cam/realmonitor", "/ucast/11",
    ]

    def get_service_name(self) -> str:
        return "rtsp"

    def scan(self) -> ScanResult:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(self.timeout)
            sock.connect((self.target, self.port))

            rtsp_request = (
                f"DESCRIBE rtsp://{self.target}:{self.port}/live/ch00_0 RTSP/1.0\r\n"
                f"CSeq: 1\r\n"
                f"User-Agent: LibVLC/3.0.0\r\n"
                f"Accept: application/sdp\r\n\r\n"
            )
            sock.send(rtsp_request.encode())
            response = sock.recv(4096)
            sock.close()

            resp_str = response.decode('utf-8', errors='ignore')
            self.result.status = "open"
            self.result.banner = resp_str[:500]

            if "RTSP/1.0" in resp_str:
                for line in resp_str.split('\r\n'):
                    if line.startswith('Server:'):
                        self.result.version = line.split(':', 1)[1].strip()
                    elif 'WWW-Authenticate' in line:
                        self.result.vulnerabilities.append(
                            "Requires authentication - check for weak/default credentials"
                        )

            accessible_streams = [p for p in self.COMMON_PATHS if self._test_rtsp_path(p)]
            if accessible_streams:
                self.result.vulnerabilities.append(f"Potentially accessible streams: {accessible_streams}")

        except Exception as e:
            self.result.status = f"error: {e}"
            logger.error("Error scanning RTSP port %s: %s", self.port, e)

        return self.result


class CustomPortScanner(BaseScanner):
    """Custom port scanner with multiple probe payloads."""

    def __init__(self, target: str, port: int, service_name: str):
        self._service_name = service_name
        super().__init__(target, port)

    def get_service_name(self) -> str:
        return self._service_name

    def scan(self) -> ScanResult:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(self.timeout)
            sock.connect((self.target, self.port))

            probes = self._get_probes()
            responses = []
            for probe_name, payload in probes:
                try:
                    sock.send(payload)
                    data = sock.recv(2048)
                    if data:
                        responses.append({
                            'probe': probe_name,
                            'response': data.hex(),
                            'ascii': data.decode('utf-8', errors='ignore')[:200],
                        })
                except Exception as e:
                    responses.append({'probe': probe_name, 'error': str(e)})

            sock.close()
            self.result.status = "open"
            self.result.banner = json.dumps(responses, indent=2, ensure_ascii=False)
            self._analyze_responses(responses)

        except Exception as e:
            self.result.status = f"error: {e}"
            logger.error("Error scanning port %s: %s", self.port, e)

        return self.result

    def _get_probes(self) -> List[tuple]:
        probes = [
            ("hello", b"\x00\x00\x00\x00"),
            ("json_probe", b'{"cmd":"info"}\r\n'),
            ("http_get", b"GET / HTTP/1.0\r\n\r\n"),
            ("binary_magic", b"\xff\xff\xff\xff"),
            ("onvif_probe", self._build_onvif_probe()),
        ]
        if self.port == 9898:
            probes.append(("monkeycom", b"MONKEYCOM_PROBE"))
        if self.port == 8899:
            probes.append(("ospf_hello", b"\x02\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"))
        return probes

    @staticmethod
    def _build_onvif_probe() -> bytes:
        probe = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope"'
            '            xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing"'
            '            xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"'
            '            xmlns:dn="http://www.onvif.org/ver10/network/wsdl">'
            '  <e:Header>'
            '    <w:MessageID>uuid:84ede3de-7dec-11d0-c360-f01234567890</w:MessageID>'
            '    <w:To e:mustUnderstand="true">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
            '    <w:Action a:mustUnderstand="true">'
            '      http://schemas.xmlsoap.org/ws/2005:04/discovery/Probe</w:Action>'
            '  </e:Header>'
            '  <e:Body>'
            '    <d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe>'
            '  </e:Body>'
            '</e:Envelope>'
        )
        return probe.encode()

    def _analyze_responses(self, responses: List[Dict]):
        for resp in responses:
            if 'response' not in resp:
                continue
            raw = bytes.fromhex(resp['response']).lower()
            if b'onvif' in raw:
                self.result.vulnerabilities.append("ONVIF protocol detected - check for authentication bypass")
            if b'{' in raw:
                self.result.vulnerabilities.append("JSON API detected - potential for command injection")


class ScannerManager:
    """Orchestrates multiple scanners against a target."""

    def __init__(self, target: str):
        self.target = target
        self.scanners: List[BaseScanner] = []
        self.results: List[ScanResult] = []

    def add_scanner(self, scanner: BaseScanner):
        self.scanners.append(scanner)

    def run_all(self) -> Dict:
        logger.info("Starting comprehensive scan of %s", self.target)

        for scanner in self.scanners:
            logger.info("Scanning %s on port %s ...", scanner.get_service_name(), scanner.port)
            try:
                result = scanner.scan()
                self.results.append(result)
                self._log_result(result)
            except Exception as e:
                logger.error("Error scanning port %s: %s", scanner.port, e)

        return self._generate_report()

    @staticmethod
    def _log_result(result: ScanResult):
        logger.info("  Status: %s", result.status)
        if result.version:
            logger.info("  Version: %s", result.version)
        if result.banner:
            logger.debug("  Banner: %s ...", result.banner[:500])
        if result.vulnerabilities:
            logger.warning("  Potential issues:")
            for vuln in result.vulnerabilities:
                logger.warning("    - %s", vuln)

    def _generate_report(self) -> Dict:
        report = {
            'target': self.target,
            'scan_time': datetime.now().isoformat(),
            'findings': [
                {
                    'port': r.port,
                    'service': r.service,
                    'status': r.status,
                    'version': r.version,
                    'banner': r.banner,
                    'vulnerabilities': r.vulnerabilities,
                }
                for r in self.results
            ],
        }
        return report


def main():
    cfg = load_scan()
    manager = ScannerManager(cfg.target)

    for port, use_ssl in cfg.http_ports:
        manager.add_scanner(HTTPScanner(cfg.target, port, use_ssl=use_ssl))
    manager.add_scanner(RTSPScanner(cfg.target, cfg.rtsp_port))
    for port, name in cfg.custom_ports:
        manager.add_scanner(CustomPortScanner(cfg.target, port, name))

    report = manager.run_all()

    safe_name = cfg.target.replace('.', '_')
    filename = f"scan_report_{safe_name}.json"
    with open(filename, "w", encoding='utf-8') as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    logger.info("Report saved to %s", filename)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    main()
