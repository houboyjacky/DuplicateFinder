import Foundation

struct ScanStore {
    let directory: URL

    static func applicationStore() -> ScanStore {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        let identifier = Bundle.main.bundleIdentifier ?? "local.duplicates.finder"
        return ScanStore(directory: support.appendingPathComponent(identifier, isDirectory: true))
    }

    private var scanURL: URL { directory.appendingPathComponent("scan.json") }
    private var editsURL: URL { directory.appendingPathComponent("selection.json") }

    func load() throws -> (scan: [String: Any], edits: [String: Any]?)? {
        guard let scan = try read(scanURL) else { return nil }
        guard scan["version"] as? Int == 1, let id = scan["id"] as? String,
              let result = scan["result"] as? [String: Any],
              result["root"] is String, result["groups"] is [[String: Any]],
              result["scanned"] is Int else { throw CocoaError(.fileReadCorruptFile) }
        let edits = try read(editsURL)
        return (scan, edits?["id"] as? String == id ? edits : nil)
    }

    func saveScan(_ scan: [String: Any]) throws {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true,
                                                attributes: [.posixPermissions: 0o700])
        try write(scan, to: scanURL)
    }

    func saveEdits(_ edits: [String: Any]) throws {
        try write(edits, to: editsURL)
    }

    private func read(_ url: URL) throws -> [String: Any]? {
        let data: Data
        do {
            data = try Data(contentsOf: url)
        } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
            return nil
        }
        guard let object = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw CocoaError(.fileReadCorruptFile)
        }
        return object
    }

    private func write(_ object: [String: Any], to url: URL) throws {
        try JSONSerialization.data(withJSONObject: object).write(to: url, options: .atomic)
    }
}
