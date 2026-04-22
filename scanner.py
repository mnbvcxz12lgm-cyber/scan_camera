#!/usr/bin/env python3
"""
IoT Camera Security Scanner Framework
针对 192.168.18.108 的多协议扫描框架
"""

import socket
import ssl
import json
import base64
import hashlib
import requests
import urllib3
from urllib.parse import urljoin
from dataclasses import dataclass
from typing import Optional, Dict, List, Callable
from abc import ABC, abstractmethod
import xml.etree.ElementTree as ET

# 禁用 SSL 警告
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

@dataclass
class ScanResult:
    """扫描结果数据类"""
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
    """扫描器基类"""
    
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
    
    def grab_banner(self, sock: socket.socket) -> Optional[str]:
        """尝试获取服务 banner"""
        try:
            sock.settimeout(self.timeout)
            # 发送常见探测 payload
            probes = [b"\r\n", b"GET / HTTP/1.0\r\n\r\n", b"\x00", b"OPTIONS / RTSP/1.0\r\n\r\n"]
            for probe in probes:
                try:
                    sock.send(probe)
                    data = sock.recv(1024)
                    if data:
                        return data.decode('utf-8', errors='ignore').strip()
                except:
                    continue
        except Exception as e:
            return None
        return None

# ==================== 具体协议扫描器 ====================

class HTTPScanner(BaseScanner):
    """HTTP/HTTPS 扫描器 (端口 80/443)"""
    
    def __init__(self, target: str, port: int, use_ssl: bool = False):
        self.use_ssl = use_ssl
        self.protocol = "https" if use_ssl else "http"
        super().__init__(target, port)
    
    def get_service_name(self) -> str:
        return "https" if self.use_ssl else "http"
    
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
                    headers={
                        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.0'
                    }
                )
                
                # 分析响应
                server = resp.headers.get('Server', 'Unknown')
                title = self._extract_title(resp.text)
                
                finding = {
                    'url': url,
                    'status_code': resp.status_code,
                    'server': server,
                    'title': title,
                    'content_type': resp.headers.get('Content-Type'),
                    'auth_required': resp.status_code == 401 or 'WWW-Authenticate' in resp.headers
                }
                findings.append(finding)
                
                # 检查常见漏洞模式
                if 'Server' in resp.headers:
                    if any(x in resp.headers['Server'].lower() for x in ['nginx', 'apache', 'lighttpd']):
                        self.result.version = resp.headers['Server']
                
            except requests.exceptions.RequestException as e:
                continue
        
        self.result.status = "open"
        self.result.banner = json.dumps(findings, indent=2, ensure_ascii=False)
        return self.result
    
    def _extract_title(self, html: str) -> Optional[str]:
        """提取 HTML 标题"""
        import re
        match = re.search(r'<title>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
        return match.group(1).strip() if match else None

class RTSPScanner(BaseScanner):
    """RTSP 扫描器 (端口 554)"""
    
    def get_service_name(self) -> str:
        return "rtsp"
    
    def scan(self) -> ScanResult:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(self.timeout)
            sock.connect((self.target, self.port))
            
            # RTSP DESCRIBE 请求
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
            
            # 解析 RTSP 响应
            if "RTSP/1.0" in resp_str:
                lines = resp_str.split('\r\n')
                for line in lines:
                    if line.startswith('Server:'):
                        self.result.version = line.split(':', 1)[1].strip()
                    elif 'WWW-Authenticate' in line:
                        self.result.vulnerabilities.append("Requires authentication - check for weak/default credentials")
            
            # 尝试常见 RTSP 路径
            common_paths = [
                "/live/ch00_0", "/live/ch01_0", "/stream1", "/stream2",
                "/video1", "/video2", "/cam/realmonitor", "/ucast/11"
            ]
            
            accessible_streams = []
            for path in common_paths:
                if self._test_rtsp_path(path):
                    accessible_streams.append(path)
            
            if accessible_streams:
                self.result.vulnerabilities.append(f"Potentially accessible streams: {accessible_streams}")
                
        except Exception as e:
            self.result.status = f"error: {str(e)}"
        
        return self.result
    
    def _test_rtsp_path(self, path: str) -> bool:
        """测试 RTSP 路径是否可访问"""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2)
            sock.connect((self.target, self.port))
            
            request = f"OPTIONS rtsp://{self.target}:{self.port}{path} RTSP/1.0\r\nCSeq: 1\r\n\r\n"
            sock.send(request.encode())
            response = sock.recv(1024)
            sock.close()
            
            return b"200 OK" in response or b"401" in response
        except:
            return False

class CustomPortScanner(BaseScanner):
    """自定义端口扫描器 (8899, 9898)"""
    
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
            
            # 尝试多种探测方式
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
                            'ascii': data.decode('utf-8', errors='ignore')[:200]
                        })
                except Exception as e:
                    responses.append({'probe': probe_name, 'error': str(e)})
            
            sock.close()
            
            self.result.status = "open"
            self.result.banner = json.dumps(responses, indent=2, ensure_ascii=False)
            
            # 分析响应特征
            self._analyze_responses(responses)
            
        except Exception as e:
            self.result.status = f"error: {str(e)}"
        
        return self.result
    
    def _get_probes(self) -> List[tuple]:
        """获取探测 payload"""
        probes = [
            ("hello", b"\x00\x00\x00\x00"),
            ("json_probe", b'{"cmd":"info"}\r\n'),
            ("xml_probe", b'<?xml version="1.0"?><probe/>\r\n'),
            ("http_get", b"GET / HTTP/1.0\r\n\r\n"),
            ("binary_magic", b"\xff\xff\xff\xff"),
            ("onvif_probe", self._build_onvif_probe()),
        ]
        
        # 针对特定端口的额外探测
        if self.port == 9898:
            probes.append(("monkeycom", b"MONKEYCOM_PROBE"))
        if self.port == 8899:
            probes.append(("ospf_hello", b"\x02\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"))
        
        return probes
    
    def _build_onvif_probe(self) -> bytes:
        """构建 ONVIF 探测包"""
        probe = '''<?xml version="1.0" encoding="UTF-8"?>
        <e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope"
                    xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing"
                    xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"
                    xmlns:dn="http://www.onvif.org/ver10/network/wsdl">
            <e:Header>
                <w:MessageID>uuid:84ede3de-7dec-11d0-c360-f01234567890</w:MessageID>
                <w:To e:mustUnderstand="true">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>
                <w:Action a:mustUnderstand="true">http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action>
            </e:Header>
            <e:Body>
                <d:Probe>
                    <d:Types>dn:NetworkVideoTransmitter</d:Types>
                </d:Probe>
            </e:Body>
        </e:Envelope>'''
        return probe.encode()
    
    def _analyze_responses(self, responses: List[Dict]):
        """分析响应特征"""
        for resp in responses:
            if 'response' in resp:
                hex_data = resp['response']
                # 检查 ONVIF 特征
                if b'onvif' in bytes.fromhex(hex_data).lower():
                    self.result.vulnerabilities.append("ONVIF protocol detected - check for authentication bypass")
                # 检查 JSON API
                if b'{' in bytes.fromhex(hex_data):
                    self.result.vulnerabilities.append("JSON API detected - potential for command injection")

class ScannerManager:
    """扫描管理器"""
    
    def __init__(self, target: str):
        self.target = target
        self.scanners: List[BaseScanner] = []
        self.results: List[ScanResult] = []
    
    def add_scanner(self, scanner: BaseScanner):
        self.scanners.append(scanner)
    
    def run_all(self) -> Dict:
        """运行所有扫描器"""
        print(f"[*] Starting comprehensive scan of {self.target}")
        print("=" * 60)
        
        for scanner in self.scanners:
            print(f"\n[+] Scanning {scanner.get_service_name()} on port {scanner.port}...")
            try:
                result = scanner.scan()
                self.results.append(result)
                self._print_result(result)
            except Exception as e:
                print(f"[-] Error scanning port {scanner.port}: {e}")
        
        return self._generate_report()
    
    def _print_result(self, result: ScanResult):
        """打印扫描结果"""
        print(f"    Status: {result.status}")
        if result.version:
            print(f"    Version: {result.version}")
        if result.banner:
            print(f"    Banner/Info:\n{result.banner[:500]}...")
        if result.vulnerabilities:
            print(f"    [!] Potential Issues:")
            for vuln in result.vulnerabilities:
                print(f"        - {vuln}")
    
    def _generate_report(self) -> Dict:
        """生成 JSON 报告"""
        report = {
            'target': self.target,
            'scan_time': str(__import__('datetime').datetime.now()),
            'findings': []
        }
        
        for r in self.results:
            report['findings'].append({
                'port': r.port,
                'service': r.service,
                'status': r.status,
                'version': r.version,
                'banner': r.banner,
                'vulnerabilities': r.vulnerabilities
            })
        
        return report

# ==================== 使用示例 ====================

def main():
    TARGET = "192.168.18.108"
    
    # 创建扫描管理器
    manager = ScannerManager(TARGET)
    
    # 添加扫描器
    manager.add_scanner(HTTPScanner(TARGET, 80, use_ssl=False))      # HTTP
    manager.add_scanner(HTTPScanner(TARGET, 443, use_ssl=True))      # HTTPS
    manager.add_scanner(RTSPScanner(TARGET, 554))                     # RTSP
    manager.add_scanner(CustomPortScanner(TARGET, 8899, "ospf-lite")) # 自定义 8899
    manager.add_scanner(CustomPortScanner(TARGET, 9898, "monkeycom")) # 自定义 9898
    
    # 运行扫描
    report = manager.run_all()
    
    # 保存报告
    with open(f"scan_report_{TARGET.replace('.', '_')}.json", "w", encoding='utf-8') as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    
    print(f"\n[*] Report saved to scan_report_{TARGET.replace('.', '_')}.json")

if __name__ == "__main__":
    main()