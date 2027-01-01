import SwiftUI

/// What /api/watch/status returns.
struct Status: Codable {
    struct Step: Codable, Identifiable {
        let id: Int
        let text: String
        let state: String
    }

    struct Prompt: Codable, Identifiable {
        let id, title, text, yes_label, no_label: String
    }

    var busy = false
    var line = ""
    var asked = ""
    var steps: [Step] = []
    var answer = ""
    var prompts: [Prompt] = []
}

struct ClaiError: LocalizedError {
    let errorDescription: String?
    init(_ text: String) { errorDescription = text }
}

/// Talks to TALOS. The iPhone does it directly, the watch through the iPhone.
@MainActor
final class Clai: ObservableObject {
    typealias Transport = (_ path: String, _ body: Data?) async throws -> Data

    @Published private(set) var status = Status()
    @Published private(set) var problem: String?
    /// A message that didn't get through, so nobody has to say it twice.
    @Published private(set) var unsent: String?

    var onFinish: () -> Void = {}
    private let transport: Transport
    private var failures = 0
    private var following: Task<Void, Never>?

    init(transport: @escaping Transport) { self.transport = transport }

    /// Keeps the status fresh while the app is open. Not tied to a screen:
    /// watchOS ends a screen's tasks as soon as another one covers it.
    func follow() {
        guard following == nil else { return }
        following = Task {
            while !Task.isCancelled {
                await refresh()
                try? await Task.sleep(nanoseconds: 2_000_000_000)
            }
        }
    }

    func unfollow() {
        following?.cancel()
        following = nil
    }

    func send(_ text: String) async {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        unsent = nil
        if await !post("message", ["text": text]) { unsent = text }
    }

    func answer(_ prompt: Status.Prompt, _ answer: String) async {
        await post("prompt", ["id": prompt.id, "answer": answer])
    }

    func stop() async { await post("stop", [:]) }

    private func refresh() async {
        do {
            let new = try JSONDecoder().decode(Status.self, from: await transport("status", nil))
            if status.busy && !new.busy { onFinish() }
            status = new
            failures = 0
            if unsent == nil { problem = nil }
        } catch is CancellationError {
        } catch {
            failures += 1
            // One lost request is normal on a watch.
            if failures > 1 { problem = error.localizedDescription }
        }
    }

    @discardableResult
    private func post(_ path: String, _ body: [String: String]) async -> Bool {
        do {
            _ = try await transport(path, JSONEncoder().encode(body))
            problem = nil
            await refresh()
            return true
        } catch {
            problem = error.localizedDescription
            return false
        }
    }
}

/// What Clai is doing, and its latest answer. The same on both devices.
struct ActivityView: View {
    @ObservedObject var clai: Clai

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                ProblemView(clai: clai)
                ForEach(clai.status.prompts) { prompt in
                    VStack(alignment: .leading, spacing: 6) {
                        Text(prompt.title).font(.headline)
                        Text(prompt.text).font(.footnote)
                        Button(prompt.yes_label) { Task { await clai.answer(prompt, "yes") } }.tint(.green)
                        Button(prompt.no_label) { Task { await clai.answer(prompt, "no") } }.tint(.red)
                    }
                    .buttonStyle(.bordered)
                }
                if clai.status.busy {
                    HStack {
                        ProgressView().fixedSize()
                        Text(clai.status.line).font(.headline)
                    }
                    if !clai.status.asked.isEmpty {
                        Text(clai.status.asked).font(.footnote).foregroundColor(.secondary)
                    }
                }
                ForEach(clai.status.steps) { step in
                    Label(step.text, systemImage: icon(step.state))
                        .font(.caption)
                        .foregroundColor(step.state == "error" ? .red : .secondary)
                        .lineLimit(3)
                }
                if clai.status.busy {
                    Button("Stop", role: .destructive) { Task { await clai.stop() } }
                        .buttonStyle(.bordered)
                }
                if !clai.status.answer.isEmpty {
                    Text(clai.status.busy || !clai.status.steps.isEmpty ? "Previous answer" : "Answer").font(.caption).foregroundColor(.secondary)
                    Text(clai.status.answer)
                } else if !clai.status.busy && clai.status.steps.isEmpty && clai.status.prompts.isEmpty {
                    Text("Nothing yet. Ask Clai something.").foregroundColor(.secondary)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 4)
        }
    }

    private func icon(_ state: String) -> String {
        switch state {
        case "ok": return "checkmark"
        case "error": return "xmark"
        case "running": return "ellipsis"
        default: return "text.bubble"
        }
    }
}

/// An error, with a way to send a lost message again.
struct ProblemView: View {
    @ObservedObject var clai: Clai

    var body: some View {
        if let problem = clai.problem {
            Text(problem).font(.footnote).foregroundColor(.orange)
        }
        if let unsent = clai.unsent {
            Button("Send again: \(unsent)") { Task { await clai.send(unsent) } }
                .lineLimit(2)
                .buttonStyle(.bordered)
        }
    }
}
