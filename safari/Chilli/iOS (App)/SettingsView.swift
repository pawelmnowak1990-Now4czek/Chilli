// The Chilli app's only screen on iPhone and iPad: server address and token, a connection test,
// and how to turn on the two ways of saving (Share sheet, Safari extension).
// SwiftUI: the screen is described as a value; @State fields are its local variables and the
// screen redraws itself when they change.

import SwiftUI

struct SettingsView: View {
    @State private var server = ChilliSettings.server
    @State private var token = ChilliSettings.token
    @State private var status: String?
    @State private var statusOK = false
    @State private var testing = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("https://chilli.example.com", text: $server)
                        .keyboardType(.URL)
                        .textContentType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    SecureField("Capture token", text: $token)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                } header: {
                    Text("Your Chilli server")
                } footer: {
                    Text("The address and the capture token of your own Chilli instance. They stay on this device.")
                }

                Section {
                    Button(testing ? "Checking…" : "Save and test connection") { saveAndTest() }
                        .disabled(testing || server.isEmpty || token.isEmpty)
                    if let status {
                        Label(status, systemImage: statusOK ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                            .foregroundStyle(statusOK ? .green : .red)
                    }
                }

                Section("Save from any app") {
                    Text("Select text, a link, a photo or a screenshot, tap Share and choose Chilli. If Chilli is not in the row, tap More and add it.")
                }

                Section("Save from Safari") {
                    Text("Settings → Apps → Safari → Extensions → Chilli: turn it on. Then tap the extensions button in Safari's address bar and choose Chilli.")
                }
            }
            .navigationTitle("Chilli")
        }
    }

    private func saveAndTest() {
        ChilliSettings.server = server
        ChilliSettings.token = token
        server = ChilliSettings.server  // shows the normalized address, e.g. with https://
        testing = true
        status = nil
        Task {
            let result = await ChilliClient().testConnection()
            testing = false
            statusOK = result == .saved
            status = statusOK ? "Connected. You can save from the Share sheet now." : result.message
        }
    }
}
