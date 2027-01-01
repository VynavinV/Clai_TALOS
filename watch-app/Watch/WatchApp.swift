import SwiftUI
import WatchConnectivity
import WatchKit

@main
struct ClaiWatchApp: App {
    @StateObject private var clai = Clai(transport: Phone.shared.call)

    var body: some Scene {
        WindowGroup { HomeView(clai: clai) }
    }
}

struct HomeView: View {
    @ObservedObject var clai: Clai
    @State private var showActivity = false

    var body: some View {
        NavigationView {
            ScrollView {
                VStack(spacing: 8) {
                    TalkButton { text in
                        showActivity = true
                        Task { await clai.send(text) }
                    }
                    NavigationLink(isActive: $showActivity) {
                        ActivityView(clai: clai).navigationTitle("Activity")
                    } label: {
                        VStack(alignment: .leading) {
                            Text("Activity")
                            Text(summary).font(.caption2).foregroundColor(.secondary).lineLimit(2)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    ProblemView(clai: clai)
                }
            }
            .navigationTitle("Clai")
        }
        .onAppear {
            clai.onFinish = { WKInterfaceDevice.current().play(.success) }
            clai.follow()
        }
    }

    private var summary: String {
        if !clai.status.prompts.isEmpty { return "Clai has a question" }
        if clai.status.busy { return clai.status.line }
        return clai.status.answer.isEmpty ? "Nothing yet" : clai.status.answer
    }
}

/// One tap, then speak.
struct TalkButton: View {
    let onText: (String) -> Void

    var body: some View {
        if #available(watchOS 9, *) {
            TextFieldLink(prompt: Text("Ask Clai")) { label } onSubmit: { onText($0) }
                .buttonStyle(.borderedProminent).tint(.blue)
        } else {
            Button(action: dictate) { label }
                .buttonStyle(.borderedProminent).tint(.blue)
        }
    }

    /// Opens dictation, or the input screen with its microphone button.
    private func dictate() {
        WKExtension.shared().visibleInterfaceController?
            .presentTextInputController(withSuggestions: nil, allowedInputMode: .plain) { results in
                if let text = results?.first as? String { onText(text) }
            }
    }

    private var label: some View {
        Label("Talk", systemImage: "mic.fill").font(.title3).frame(maxWidth: .infinity, minHeight: 56)
    }
}

/// Sends requests through the iPhone app, which iOS wakes when needed.
final class Phone: NSObject, WCSessionDelegate {
    static let shared = Phone()

    override private init() {
        super.init()
        WCSession.default.delegate = self
        WCSession.default.activate()
    }

    func call(_ path: String, _ body: Data?) async throws -> Data {
        let session = WCSession.default
        guard session.activationState == .activated, session.isReachable else {
            throw ClaiError("Can't reach your iPhone. Keep it nearby and unlock it once after a restart.")
        }
        var message: [String: Any] = ["path": path]
        message["body"] = body
        return try await withCheckedThrowingContinuation { done in
            let silence = ClaiError("Your iPhone didn't answer. Open Clai on it once.")
            var finished = false
            func finish(_ result: Result<Data, Error>) {
                DispatchQueue.main.async {
                    if !finished { done.resume(with: result) }
                    finished = true
                }
            }
            session.sendMessage(message, replyHandler: { reply in
                if let data = reply["data"] as? Data {
                    finish(.success(data))
                } else {
                    finish(.failure(ClaiError(reply["error"] as? String ?? "The iPhone app didn't answer.")))
                }
            }, errorHandler: { _ in finish(.failure(silence)) })
            // A reply can get lost without either handler being called.
            DispatchQueue.main.asyncAfter(deadline: .now() + 20) { finish(.failure(silence)) }
        }
    }

    func session(_: WCSession, activationDidCompleteWith _: WCSessionActivationState, error _: Error?) {}
}
