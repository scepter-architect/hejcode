class LazyComponent:
	def __init__(self, factory):
		self.x_factory = factory

	def __set_name__(self, owner, name):
		self.x_name = name

	def __get__(self, obj, owner=None):
		if obj is None:
			return self
		component = self.x_factory(obj)
		obj.__dict__[self.x_name] = component
		return component
