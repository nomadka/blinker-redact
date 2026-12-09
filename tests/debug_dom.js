() => {
    const elements = document.querySelectorAll('input, textarea, select');
    return Array.from(elements).map(el => ({
        tag: el.tagName.toLowerCase(),
        type: el.type,
        name: el.name,
        id: el.id,
        value: el.value,
        tagName: el.tagName
    });
}
