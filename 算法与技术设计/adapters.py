"""小组集成入口。Mesa 与 matplotlib 仅在调用相应入口时加载。"""
from simulation import Simulation


def mesa_model(scene, opened, seed):
    from mesa import Model

    class EvacuationModel(Model):
        def __init__(self):
            super().__init__(seed=seed)
            self.engine = Simulation(scene, opened, seed)

        def step(self):
            self.engine.step()

    return EvacuationModel()


def plot_heat(scene, results, filename):
    import numpy as np
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    from simulation import BLOCK

    fig, axes = plt.subplots(1, len(results), squeeze=False, figsize=(5 * len(results), 4))
    vmax = max(0.01, max(np.max(r['density']) for r in results.values()))
    for ax, (label, result) in zip(axes.flat, results.items()):
        floor = scene.floor.copy()
        for gate in label:
            for y, x in scene.exits[gate]:
                floor[y, x] = True
                ax.plot(x, y, 'g^')
        ax.set_facecolor('#414951')
        density = np.ma.masked_where(~floor, result['density'])
        im = ax.imshow(density, vmin=0, vmax=vmax, cmap='magma', interpolation='nearest')
        for y, x in np.argwhere(np.asarray(result['flagged']) > 0):
            ax.add_patch(Rectangle((x*BLOCK-.5, y*BLOCK-.5), BLOCK, BLOCK,
                                   fill=False, edgecolor='cyan', linewidth=.7))
        ax.set_title(label)
    fig.colorbar(im, ax=axes.ravel().tolist(), label='persons / m²')
    fig.savefig(filename, dpi=160, bbox_inches='tight')
    plt.close(fig)
