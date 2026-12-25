import SwiftUI

/// Dark or light, and the accent color: the web app's Appearance, for this iPhone.
struct AppearanceView: View {
    @Bindable private var theme = Theme.shared
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        CardList {
            Section("Mode") {
                Picker("Mode", selection: $theme.mode) {
                    ForEach(Theme.Mode.allCases) { Text($0.title).tag($0) }
                }
                .pickerStyle(.segmented)
                .accessibilityIdentifier("mode")
            }

            Section {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 46), spacing: 10)], spacing: 10) {
                    ForEach(Theme.accents, id: \.hex) { swatch($0.name, $0.hex) }
                }
                .padding(.vertical, 6)
                ColorPicker("Any color", selection: custom, supportsOpacity: false)
                    .accessibilityIdentifier("anyColor")
                if isOwn {
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 14) { own }
                        VStack(alignment: .leading, spacing: 8) { own }
                    }
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
                    .accessibilityIdentifier("ownColor")
                }
            } header: {
                Text("Accent color")
            } footer: {
                Text("Any color you pick is used exactly as it is on buttons, bars and badges. Words get the nearest shade of it that can be read.")
            }

            Section("Preview") {
                preview
            }
        }
        .navigationTitle("Appearance")
        .navigationBarTitleDisplayMode(.inline)
    }

    private var custom: Binding<Color> {
        Binding(get: { Color(hex: theme.pick) }, set: { theme.pick = $0.hex })
    }

    /// Not one of the ready-made ones.
    private var isOwn: Bool { !Theme.accents.contains { $0.hex == theme.pick } }

    /// A color of the person's own, and the shade words get where that's another one.
    @ViewBuilder private var own: some View {
        dot(Color(hex: theme.pick), "Your color \(Theme.hex(theme.pick))")
        if (scheme == .dark ? theme.paints.dark : theme.paints.light).text != theme.pick { dot(theme.accent, "For words") }
    }

    private func dot(_ color: Color, _ words: String) -> some View {
        HStack(spacing: 6) {
            Circle().fill(color).frame(width: 12, height: 12).overlay(Circle().strokeBorder(Theme.line))
            Text(words)
        }
        .accessibilityElement(children: .combine)
    }

    private func swatch(_ name: String, _ hex: UInt32) -> some View {
        let on = hex == theme.pick
        return Button {
            theme.pick = hex
        } label: {
            Circle()
                .fill(Color(hex: Theme.tame(hex, dark: scheme == .dark)))
                .frame(width: 34, height: 34)
                .overlay {
                    if on { Image(systemName: "checkmark").font(.footnote.bold()).foregroundStyle(theme.accentInk) }
                }
                .padding(4)
                .overlay(Circle().strokeBorder(on ? Theme.ink : Color.clear, lineWidth: 2))
                .frame(minWidth: 44, minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(name)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// A little of everything the accent touches, as the web app's preview shows.
    private var preview: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 8) {
                Mark(size: 26)
                Text("OneNAS").font(.headline)
            }
            HStack {
                Label("Photos", systemImage: "photo.on.rectangle").fontWeight(.semibold)
                Spacer()
                Text("18k").font(.caption.weight(.semibold)).padding(.horizontal, 7).padding(.vertical, 1)
                    .background(theme.accent.opacity(0.18), in: Capsule())
            }
            .foregroundStyle(theme.accent)
            .padding(.horizontal, 12)
            .padding(.vertical, 9)
            .background(theme.soft, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            HStack(spacing: 8) {
                Chip(text: "Bills")
                Chip(text: "2026", filled: true)
                Spacer()
                Button("Save") {}.buttonStyle(.primary)
            }
            ProgressView(value: 0.62).tint(theme.fill)
        }
        .padding(.vertical, 6)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}
