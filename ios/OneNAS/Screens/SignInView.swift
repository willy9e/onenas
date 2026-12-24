import SwiftUI

/// Password, a name when the NAS has more than one account, and the two-step code when it asks.
struct SignInView: View {
    @Environment(Session.self) private var session
    @State private var name = ""
    @State private var password = ""
    @State private var code = ""
    @State private var wantsCode = false
    @State private var busy = false
    @State private var problem: String?
    @FocusState private var focus: Field?

    enum Field { case name, password, code }

    var body: some View {
        NavigationStack {
            CardForm {
                Section {
                    if session.auth?.accounts == true {
                        TextField("Name (leave empty for the owner)", text: $name)
                            .textContentType(.username)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .focused($focus, equals: .name)
                            .submitLabel(.next)
                            .onSubmit { focus = .password }
                            .accessibilityIdentifier("name")
                    }
                    SecureField("Password", text: $password)
                        .textContentType(.password)
                        .focused($focus, equals: .password)
                        .submitLabel(.go)
                        .onSubmit { Task { await go() } }
                        .accessibilityIdentifier("password")
                    if wantsCode {
                        TextField("6-digit code or a recovery code", text: $code)
                            .textContentType(.oneTimeCode)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .focused($focus, equals: .code)
                            .submitLabel(.go)
                            .onSubmit { Task { await go() } }
                            .accessibilityIdentifier("code")
                    }
                } header: {
                    Text("Sign in to \(session.host)")
                } footer: {
                    if wantsCode {
                        Text("Enter the code from your authenticator app.")
                    }
                }

                if session.warnsAboutHTTP {
                    Section {
                        Label("This address isn't on your home network and doesn't use https, so your password could be read on the way. Tailscale or https keeps it private.",
                              systemImage: "lock.open.trianglebadge.exclamationmark")
                            .font(.footnote)
                            .foregroundStyle(.orange)
                    }
                }

                Section {
                    Button {
                        Task { await go() }
                    } label: {
                        HStack {
                            Text("Sign in")
                            Spacer()
                            if busy { ProgressView() }
                        }
                    }
                    .disabled(busy || password.isEmpty || (wantsCode && code.isEmpty))
                    .accessibilityIdentifier("signin")
                }

                if let words = problem ?? session.notice {
                    Section {
                        Label(words, systemImage: "exclamationmark.triangle.fill")
                            .foregroundStyle(problem == nil ? Color.secondary : Color.red)
                            .accessibilityIdentifier("problem")
                    }
                }

                Section {
                    Button("Use a different address") { session.changeServer() }
                        .font(.footnote)
                }
            }
            .navigationTitle("OneNAS")
        }
        .onAppear { focus = session.auth?.accounts == true ? .name : .password }
        .task {
            // The app may have last asked before it was signed in, or never: a NAS with several
            // accounts needs the name field, and it only says so here.
            let had = session.auth?.accounts == true
            await session.refreshAuth()
            if !had, session.auth?.accounts == true, name.isEmpty, password.isEmpty { focus = .name }
        }
    }

    private func go() async {
        guard !busy, !password.isEmpty else { return }
        busy = true
        problem = nil
        defer { busy = false }
        do {
            try await session.signIn(password: password, name: name.trimmingCharacters(in: .whitespaces), code: wantsCode ? code.trimmingCharacters(in: .whitespaces) : nil)
        } catch APIError.needsCode(let words) {
            if wantsCode { problem = words }        // the first time it's only asking
            wantsCode = true
            code = ""
            focus = .code
        } catch {
            problem = error.localizedDescription
            if case APIError.wrongPassword = error { password = "" }
        }
    }
}
