import Security
import UIKit
import WatchConnectivity

/// The connection to TALOS. Address and token live in the keychain.
final class Server: ObservableObject {
    static let shared = Server()

    private struct Login: Codable { let server: URL, token: String }
    private struct Paired: Decodable { let token: String }

    @Published private(set) var connected = false
    @Published var address = ""
    @Published var code = ""
    private var login: Login? { didSet { connected = login != nil } }

    private init() {
        login = Keychain.load().flatMap { try? JSONDecoder().decode(Login.self, from: $0) }
        connected = login != nil
    }

    /// clai-talos://pair?server=…&code=…, from the Companion page. It only fills
    /// in the form: any website could open such a link, so the user confirms.
    func open(_ url: URL) {
        let query = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        guard url.host == "pair" else { return }
        address = query.first { $0.name == "server" }?.value ?? ""
        code = query.first { $0.name == "code" }?.value ?? ""
        login = nil
    }

    @MainActor
    func pair() async throws {
        var text = address.trimmingCharacters(in: .whitespacesAndNewlines)
        if !text.contains("://") { text = "https://" + text }
        guard let typed = URLComponents(string: text), typed.scheme == "https", let host = typed.host,
              let server = URL(string: "https://\(host)\(typed.port.map { ":\($0)" } ?? "")")
        else { throw ClaiError("Use the https:// address of your dashboard.") }
        let body = try JSONEncoder().encode(["code": code, "name": UIDevice.current.name])
        let data = try await request(server, "pair", body, token: nil)
        let new = Login(server: server, token: try JSONDecoder().decode(Paired.self, from: data).token)
        guard Keychain.save(try JSONEncoder().encode(new)) else { throw ClaiError("Couldn't save the connection on this iPhone.") }
        login = new
        code = ""
    }

    func disconnect() {
        Keychain.delete()
        login = nil
    }

    func call(_ path: String, _ body: Data?) async throws -> Data {
        guard let login = login else { throw ClaiError("Open Clai on your iPhone and connect it first.") }
        return try await request(login.server, path, body, token: login.token)
    }

    private func request(_ server: URL, _ path: String, _ body: Data?, token: String?) async throws -> Data {
        var request = URLRequest(url: server.appendingPathComponent("api/watch/" + path), timeoutInterval: 15)
        request.httpBody = body
        request.httpMethod = body == nil ? "GET" : "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let token = token { request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        let data: Data, response: URLResponse
        do { (data, response) = try await URLSession.shared.data(for: request) } catch let error as URLError {
            if error.code == .cancelled { throw CancellationError() }
            throw ClaiError("Can't reach Clai. Check that Tailscale is on on your iPhone.")
        }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        if (200..<300).contains(status) { return data }
        if status == 404 { throw ClaiError("Your TALOS is too old for this app. Update and restart it.") }
        if status == 401 { throw ClaiError("This iPhone was disconnected. Connect it again from the Companion page.") }
        let reason = (try? JSONDecoder().decode([String: String].self, from: data))?["error"]
        throw ClaiError(reason ?? "Clai had a problem (\(status)).")
    }
}

/// Passes the watch's requests on.
final class WatchRelay: NSObject, WCSessionDelegate {
    override init() {
        super.init()
        guard WCSession.isSupported() else { return }
        WCSession.default.delegate = self
        WCSession.default.activate()
    }

    func session(_: WCSession, didReceiveMessage message: [String: Any], replyHandler: @escaping ([String: Any]) -> Void) {
        let path = message["path"] as? String ?? "", body = message["body"] as? Data
        // Keeps the app running until the answer is back when it was woken in the background.
        let background = UIApplication.shared.beginBackgroundTask()
        Task {
            do { replyHandler(["data": try await Server.shared.call(path, body)]) } catch {
                replyHandler(["error": error.localizedDescription])
            }
            await UIApplication.shared.endBackgroundTask(background)
        }
    }

    func session(_: WCSession, activationDidCompleteWith _: WCSessionActivationState, error _: Error?) {}
    func sessionDidBecomeInactive(_: WCSession) {}
    func sessionDidDeactivate(_ session: WCSession) { session.activate() }
}

enum Keychain {
    private static let item: [CFString: Any] = [kSecClass: kSecClassGenericPassword, kSecAttrService: "clai-talos"]

    static func load() -> Data? {
        var result: CFTypeRef?
        SecItemCopyMatching(item.merging([kSecReturnData: true]) { $1 } as CFDictionary, &result)
        return result as? Data
    }

    static func save(_ data: Data) -> Bool {
        delete()
        // Readable while locked, or the watch would stop working with the phone in a pocket.
        let new = item.merging([kSecValueData: data, kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]) { $1 }
        return SecItemAdd(new as CFDictionary, nil) == errSecSuccess
    }

    static func delete() { SecItemDelete(item as CFDictionary) }
}
