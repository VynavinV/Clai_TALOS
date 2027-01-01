import SwiftUI

@main
struct ClaiPhoneApp: App {
    @StateObject private var server = Server.shared
    @StateObject private var clai = Clai(transport: Server.shared.call)
    private let relay = WatchRelay() // from launch on: the watch can start the app in the background

    var body: some Scene {
        WindowGroup {
            NavigationView {
                if server.connected { ChatView(clai: clai, server: server) } else { ConnectView(server: server) }
            }
            .navigationViewStyle(.stack)
            .onOpenURL(perform: server.open)
        }
    }
}

struct ChatView: View {
    @ObservedObject var clai: Clai
    @ObservedObject var server: Server
    @State private var text = ""

    var body: some View {
        VStack {
            ActivityView(clai: clai)
            HStack {
                TextField("Ask Clai", text: $text).textFieldStyle(.roundedBorder).submitLabel(.send).onSubmit(send)
                Button(action: send) { Image(systemName: "arrow.up.circle.fill").font(.title) }
                    .accessibilityLabel("Send")
                    .disabled(text.isEmpty)
            }
        }
        .padding()
        .navigationTitle("Clai")
        .toolbar { Button("Disconnect") { server.disconnect() } }
        .onAppear(perform: clai.follow)
        .onDisappear(perform: clai.unfollow)
    }

    private func send() {
        let message = text
        text = ""
        Task { await clai.send(message) }
    }
}

struct ConnectView: View {
    @ObservedObject var server: Server
    @State private var working = false
    @State private var problem: String?

    var body: some View {
        Form {
            Section {
                Text("Turn on Tailscale on this iPhone. Then open the Companion page of your Clai dashboard in Safari and tap Connect This iPhone.")
            }
            Section {
                TextField("Dashboard address", text: $server.address)
                    .keyboardType(.URL).textInputAutocapitalization(.never).disableAutocorrection(true)
                TextField("Code", text: $server.code).keyboardType(.numberPad)
                Button(working ? "Connecting…" : "Connect") {
                    working = true
                    Task {
                        do { try await server.pair(); problem = nil } catch { problem = error.localizedDescription }
                        working = false
                    }
                }
                .disabled(working || server.address.isEmpty || server.code.isEmpty)
            } footer: {
                if let problem = problem { Text(problem).foregroundColor(.red) }
            }
        }
        .navigationTitle("Connect to Clai")
    }
}
