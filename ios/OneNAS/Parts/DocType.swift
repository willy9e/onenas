import SwiftUI

/// Document types: what a paper is about, whatever its file format (app/onenas/doctypes.py).
enum DocType {
    /// The NAS's own word for a file that fits no type. It isn't a file format, so it's shown as what it means.
    static let other = "other"

    /// As a list or a file's page writes it: "Business Filing".
    static func name(_ type: String) -> String { type == other ? "Uncategorized" : type.capitalized }

    /// As the small chip beside a file writes it, the way the NAS does: "business filing".
    static func chip(_ type: String) -> String { type == other ? "Uncategorized" : type }

    struct Group: Hashable, Identifiable {
        /// Nil for the types that stand under no heading.
        var label: String?
        var types: [String]

        var id: String { label ?? "" }
    }

    /// `types` under the NAS's headings, each heading once and only when something is under it. An older NAS has no
    /// headings: then it's one list, in the order it came. So is what no heading takes, at the end.
    static func grouped(_ types: [String], by headings: [ServerConfig.DocTypeGroup]?) -> [Group] {
        var left = types, groups: [Group] = []
        for heading in headings ?? [] {
            let here = left.filter(heading.types.contains)
            guard !here.isEmpty else { continue }
            groups.append(Group(label: heading.label, types: here))
            left.removeAll(where: heading.types.contains)
        }
        return left.isEmpty ? groups : groups + [Group(label: nil, types: left)]
    }
}

/// The rows of a picker of document types, under their headings.
struct DocTypeChoices<Tag: Hashable>: View {
    var types: [String]
    var config: ServerConfig?
    var tag: (String) -> Tag

    var body: some View {
        ForEach(DocType.grouped(types, by: config?.docTypeGroups)) { group in
            if let label = group.label {
                Section(label) { rows(group.types) }
            } else {
                rows(group.types)
            }
        }
    }

    private func rows(_ types: [String]) -> some View {
        ForEach(types, id: \.self) { Text(DocType.name($0)).tag(tag($0)) }
    }
}
