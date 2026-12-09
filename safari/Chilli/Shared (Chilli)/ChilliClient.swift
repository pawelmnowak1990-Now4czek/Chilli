// Talks to the Chilli server: POST /capture, the same endpoint the browser extension and the
// iPhone Shortcuts use. The server answers 202 at once and processes the save in the background.
//
//   JSON {"url": ...}                  -> link
//   JSON {"text": ..., "url": ...}     -> selected text (url optional)
//   form with an "image" file (+ url)  -> screenshot or photo

import Foundation

/// What the server said, in words the person can act on.
enum ChilliResult: Equatable {
    case saved
    case notConfigured
    case wrongToken
    case rejected(String)
    case noConnection(String)

    var message: String {
        switch self {
        case .saved: return "Saved to Chilli"
        case .notConfigured: return "Open the Chilli app and enter your server and token"
        case .wrongToken: return "Wrong token: fix it in the Chilli app"
        case .rejected(let detail): return "Chilli rejected the save: \(detail)"
        case .noConnection(let detail): return "No connection to your Chilli server: \(detail)"
        }
    }
}

struct ChilliClient {
    var server: String = ChilliSettings.server
    var token: String = ChilliSettings.token

    func saveLink(_ url: URL) async -> ChilliResult {
        await sendJSON(["url": url.absoluteString])
    }

    func saveText(_ text: String, url: URL?) async -> ChilliResult {
        var body: [String: String] = ["text": text]
        if let url, url.scheme?.hasPrefix("http") == true { body["url"] = url.absoluteString }
        return await sendJSON(body)
    }

    func saveImage(_ jpeg: Data, url: URL?) async -> ChilliResult {
        // multipart/form-data: fields separated by a random boundary line, the way a browser sends a form.
        let boundary = "chilli-\(UUID().uuidString)"
        var body = Data()
        func line(_ text: String) { body.append(Data((text + "\r\n").utf8)) }
        if let url, url.scheme?.hasPrefix("http") == true {
            line("--\(boundary)")
            line("Content-Disposition: form-data; name=\"url\"")
            line("")
            line(url.absoluteString)
        }
        line("--\(boundary)")
        line("Content-Disposition: form-data; name=\"image\"; filename=\"share.jpg\"")
        line("Content-Type: image/jpeg")
        line("")
        body.append(jpeg)
        line("")
        line("--\(boundary)--")
        return await send(body, contentType: "multipart/form-data; boundary=\(boundary)")
    }

    /// Same check as the browser extension: an empty JSON body is a valid request with a valid
    /// token (422, nothing to save) and 401 with a wrong one. Nothing is saved.
    func testConnection() async -> ChilliResult {
        let result = await send(Data("{}".utf8), contentType: "application/json", acceptedStatus: 422)
        return result
    }

    // --- helpers --------------------------------------------------------------------------------

    private func sendJSON(_ fields: [String: String]) async -> ChilliResult {
        guard let body = try? JSONSerialization.data(withJSONObject: fields) else {
            return .rejected("could not encode the request")
        }
        return await send(body, contentType: "application/json")
    }

    private func send(_ body: Data, contentType: String, acceptedStatus: Int = 202) async -> ChilliResult {
        guard !server.isEmpty, !token.isEmpty else { return .notConfigured }
        guard let endpoint = URL(string: server + "/capture") else {
            return .noConnection("the server address is not valid")
        }
        var request = URLRequest(url: endpoint, timeoutInterval: 30)
        request.httpMethod = "POST"
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue(contentType, forHTTPHeaderField: "Content-Type")
        request.httpBody = body
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            if status == acceptedStatus { return .saved }
            if status == 401 { return .wrongToken }
            let detail = String(data: data.prefix(200), encoding: .utf8) ?? ""
            return .rejected("\(status) \(detail)")
        } catch {
            return .noConnection(error.localizedDescription)
        }
    }
}
