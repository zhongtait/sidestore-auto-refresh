// LC_REFRESH_DASHBOARD_V6
private extension LCAppListView {
    var displayLanguage: V3AppLanguage { .resolve(selectedDisplayLocale.identifier) }

    var library: some View {
        let scope: LCAppScope = V3ContainerPlacement.isSecondary ? .guests : searchContext.scope
        let query = searchContext.debouncedQuery
        let sideloaded = sideStoreStatus.installedApps.filter {
            LCAppScope.matches(query, name: $0.name, bundleID: $0.bundleID)
        }
        let guestCount = filteredApps.count + (sharedModel.isHiddenAppUnlocked ? filteredHiddenApps.count : 0)
        let noGuests = scope == .sideloaded || guestCount == 0
        let noSideloaded = scope == .guests || (sideloaded.isEmpty && !sideStoreStatus.isStale && !sideStoreStatus.loading)
        return VStack(spacing: 14) {
            if !V3ContainerPlacement.isSecondary { categoryPicker.padding(.horizontal) }
            if scope != .guests {
                V3InstalledAppsSection(apps: sideloaded, searching: !query.isEmpty)
            }
            if scope != .sideloaded {
                LCAdaptivePair {
                    LCAppSectionTitle(title: "Guests", count: guestCount)
                        .onTapGesture(count: 3) { Task { await authenticateUser() } }
                } trailing: {
                    sortMenu
                }
                .padding(.horizontal)
                guestCollection.transaction { transaction in
                    if reduceMotion { transaction.disablesAnimations = true }
                }
            }
            if !query.isEmpty && noGuests && noSideloaded {
                Label {
                    Text(verbatim: displayLanguage.noMatchingApps)
                } icon: { Image(systemName: "magnifyingglass") }
                .foregroundColor(.secondary).padding()
            }
        }
        .padding(.top, 8)
        .frame(maxWidth: 1120)
        .frame(maxWidth: .infinity)
    }

    @ViewBuilder var categoryPicker: some View {
        let picker = Picker("My Apps", selection: $searchContext.scope) {
            Text(verbatim: displayLanguage.allAppsTitle).tag(LCAppScope.all)
            Text("Sideloaded").tag(LCAppScope.sideloaded)
            Text("Guests").tag(LCAppScope.guests)
        }
        .labelsHidden()
        if typeSize >= .xxLarge || displayLanguage == .russian {
            picker.pickerStyle(.menu).frame(minHeight: 44)
        } else {
            picker.pickerStyle(.segmented)
        }
    }

    var sortMenu: some View {
        Menu {
            // LC_SORT_PICKER
        } label: {
            Label("Sort by", systemImage: "arrow.up.arrow.down")
                .font(.subheadline.weight(.medium))
                .frame(minWidth: 44, minHeight: 44)
                .contentShape(Rectangle())
        }
    }

    @ViewBuilder var guestCollection: some View {
        renderAppCollection(apps: filteredApps)
            .padding(.horizontal)
            .animation(searchContext.isTyping ? nil : .easeInOut, value: filteredApps)
        if searchContext.debouncedQuery.isEmpty || (sharedModel.isHiddenAppUnlocked && !filteredHiddenApps.isEmpty) {
            // LC_HIDDEN_COLLECTION
        }
    }
}
