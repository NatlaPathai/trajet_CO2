// Le composant Folium est dans une iframe : 100vh y désigne la hauteur de
// l'iframe, pas celle de la fenêtre. Lire la fenêtre parente puis prévenir
// Streamlit permet d'adapter ensemble la carte et son cadre.
function fitMapToViewport(map) {
    const frame = window.frameElement;
    if (!frame) return;
    const hostWindow = window.parent;
    const host = frame.closest('.st-key-route_map') || frame.parentElement;
    const scroller = hostWindow.document.querySelector('[data-testid="stMain"]');
    let lastSize = '';
    let animation = null;

    function resize() {
        animation = null;
        if (!frame.isConnected) return cleanup();
        // Ajouter le défilement conserve la même hauteur même lorsque l'on
        // consulte les résultats plus bas dans la page pendant un redimensionnement.
        const top = host.getBoundingClientRect().top + (scroller ? scroller.scrollTop : 0);
        const viewport = hostWindow.visualViewport ? hostWindow.visualViewport.height : hostWindow.innerHeight;
        const height = Math.max(240, Math.floor(viewport - Math.max(0, top)));
        const size = height + ':' + host.clientWidth;
        if (size === lastSize) return;
        lastSize = size;
        map.getContainer().style.height = height + 'px';
        // Protocole du composant Streamlit, limité à son propre cadre.
        hostWindow.postMessage({isStreamlitMessage: true,
            type: 'streamlit:setFrameHeight', height: height}, '*');
        map.invalidateSize({pan: false});
    }

    function schedule() {
        if (animation === null) animation = window.requestAnimationFrame(resize);
    }
    function onComponentRender(event) {
        if (event.data && event.data.type === 'streamlit:render') {
            // Une mise à jour de couche peut rétablir la hauteur de secours du
            // composant : réappliquer la hauteur disponible après son rendu.
            lastSize = '';
            window.requestAnimationFrame(schedule);
        }
    }
    const observer = new hostWindow.ResizeObserver(schedule);
    function cleanup() {
        observer.disconnect();
        hostWindow.removeEventListener('resize', schedule);
        window.removeEventListener('message', onComponentRender);
        if (hostWindow.visualViewport) hostWindow.visualViewport.removeEventListener('resize', schedule);
        if (animation !== null) window.cancelAnimationFrame(animation);
    }
    observer.observe(host);
    hostWindow.addEventListener('resize', schedule);
    window.addEventListener('message', onComponentRender);
    if (hostWindow.visualViewport) hostWindow.visualViewport.addEventListener('resize', schedule);
    window.addEventListener('pagehide', cleanup, {once: true});
    map.on('unload', cleanup);
    // Attendre que le composant ait fini son premier rendu avant de remplacer
    // sa hauteur initiale fixe ; aucun clic de l'utilisateur n'est nécessaire.
    window.requestAnimationFrame(schedule);
}
