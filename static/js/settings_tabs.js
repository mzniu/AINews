(function () {
    document.querySelectorAll('.settings-tab[data-tab]').forEach((btn) => {
        btn.addEventListener('click', () => {
            const tab = btn.dataset.tab;
            if (!tab) return;
            document.querySelectorAll('.settings-tab[data-tab]').forEach((b) => b.classList.toggle('active', b === btn));
            document.querySelectorAll('.settings-panel').forEach((panel) => {
                panel.hidden = panel.id !== `panel-${tab}`;
            });
            if (tab === 'ingestion') {
                window.loadIngestionSettings?.();
                window.loadMediaPipelineSettings?.();
            }
            if (tab === 'hot-radar') {
                window.loadHotRadarSettings?.();
            }
            if (tab === 'scoring') {
                if (!window.scoringSettingsDirty?.()) {
                    window.loadScoringSettings?.();
                }
                window.loadScoringRulesSettings?.();
            }
            if (tab === 'image-scoring') {
                window.loadImageScoringSettings?.();
            }
            if (tab === 'cover-image') {
                window.loadCoverImageSettings?.();
            }
            if (tab === 'render-templates') {
                window.loadRenderTemplateSettings?.();
            }
            if (tab === 'video-renderer') {
                window.loadVideoRendererSettings?.();
            }
            if (tab === 'title-prompts') {
                window.loadTitlePromptSettings?.();
            }
            if (tab === 'usage') {
                window.loadTokenUsage?.();
            }
            if (tab === 'industry') {
                window.loadIndustrySettings?.();
            }
            if (tab === 'knowledge-graph') {
                window.loadKnowledgeGraphSettings?.();
            }
            if (tab === 'about') {
                window.loadAppUpdateSettings?.();
            }
        });
    });

    function showHash() {
        const hash = (location.hash || '').replace('#', '');
        if (!hash) return;
        document.querySelector(`.settings-tab[data-tab="${hash}"]`)?.click();
    }

    showHash();
    window.addEventListener('hashchange', showHash);
})();
