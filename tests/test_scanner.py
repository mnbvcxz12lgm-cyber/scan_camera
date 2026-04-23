"""Tests for scanner module."""

from scanner import ScanResult, ScannerManager


def test_scan_result_defaults():
    r = ScanResult(port=80, service="http", status="open")
    assert r.port == 80
    assert r.vulnerabilities == []
    assert r.banner is None
    assert r.version is None


def test_scan_result_custom_vulns():
    r = ScanResult(port=80, service="http", status="open",
                   vulnerabilities=["vuln1", "vuln2"])
    assert len(r.vulnerabilities) == 2


def test_scan_result_post_init_creates_list():
    r = ScanResult(port=80, service="http", status="open")
    # vulnerabilities should be a new list each time
    r2 = ScanResult(port=443, service="https", status="open")
    r.vulnerabilities.append("x")
    assert "x" not in r2.vulnerabilities


def test_manager_generate_report():
    mgr = ScannerManager("10.0.0.1")
    r = ScanResult(port=80, service="http", status="open", version="nginx/1.18")
    r.vulnerabilities.append("test-vuln")
    mgr.results.append(r)

    report = mgr._generate_report()
    assert report["target"] == "10.0.0.1"
    assert "scan_time" in report
    assert len(report["findings"]) == 1
    assert report["findings"][0]["version"] == "nginx/1.18"
    assert report["findings"][0]["vulnerabilities"] == ["test-vuln"]
